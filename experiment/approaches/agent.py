import json

from experiment import config
from experiment.approaches.base import GenerationApproach
from experiment.approaches.examples import get_examples
from experiment.llm.client import make_client
from experiment.rag.retriever import retrieve_with_hyde
from experiment.rag.archunit_examples import get_code, list_names, NAMES_FOR_TOOL_DESCRIPTION

try:
    import javalang
    _JAVALANG_AVAILABLE = True
except ImportError:
    _JAVALANG_AVAILABLE = False

# ---------------------------------------------------------------------------
# Tool definitions (Mistral function-calling format; Anthropic adapter converts)
# ---------------------------------------------------------------------------

def _build_tools() -> list[dict]:
    return [
        {
            "type": "function",
            "function": {
                "name": "search_archunit_docs",
                "description": (
                    "Search the ArchUnit documentation for API details relevant "
                    "to a specific architectural constraint type (e.g., layering rules, "
                    "dependency constraints, naming conventions, package placement)."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {
                            "type": "string",
                            "description": "A descriptive search query, e.g. 'layer rule dependency check'",
                        }
                    },
                    "required": ["query"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_archunit_example",
                "description": (
                    "Retrieve the complete code for a real ArchUnit example rule from the "
                    "official ArchUnit-Examples repository. "
                    "Look at the rule names below, pick the one closest to the constraint "
                    "you need to implement, then call this tool with that name.\n\n"
                    f"Available rules:\n{NAMES_FOR_TOOL_DESCRIPTION}"
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "rule_name": {
                            "type": "string",
                            "description": "Exact rule name from the list above.",
                        }
                    },
                    "required": ["rule_name"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "check_java_syntax",
                "description": (
                    "Validate whether a Java code snippet has correct syntax. "
                    "Returns {valid: bool, error: str|null}."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "code": {
                            "type": "string",
                            "description": "Complete Java source code to validate.",
                        }
                    },
                    "required": ["code"],
                },
            },
        },
    ]

_SYSTEM_PROMPT_TEMPLATE = """\
You are an expert software architect and test engineer specialized in Java and ArchUnit.

Your task is to generate a single ArchUnit test that verifies whether an architectural design rule \
— derived from a code review comment — is satisfied in the codebase.

You have access to three tools:
1. get_archunit_example(rule_name) — retrieves the code for a real ArchUnit example rule.
   Use this first: read the available rule names in the tool description, pick the closest one,
   and use its code as a starting point for your test.
2. search_archunit_docs(query) — retrieves ArchUnit API documentation excerpts.
   Use this when the example is not enough and you need more API details.
3. check_java_syntax(code) — validates that Java code has correct syntax.

Recommended workflow:
  1. Call get_archunit_example with the rule name that best matches the constraint type.
  2. Adapt the returned code to the specific design rule (replace package patterns, class names, etc.).
  3. If you need more API details, call search_archunit_docs.
  4. Call check_java_syntax to confirm the test has no syntax errors.
  5. If there are errors, fix the code and call check_java_syntax again.
  6. When done, output ONLY the final Java test class (no markdown, no explanations).

If you cannot derive a clear architectural constraint from the comment, output exactly:
NO_ARCHITECTURAL_TEST_POSSIBLE

Examples of the expected output format:

Example 1:
{example_test_1}

Example 2:
{example_test_2}"""


class AgentApproach(GenerationApproach):
    @property
    def name(self) -> str:
        return "agent"

    def __init__(self):
        self._client = make_client()

    def _call_tool(self, name: str, arguments: dict) -> str:
        if name == "get_archunit_example":
            rule_name = arguments.get("rule_name", "")
            code = get_code(rule_name)
            if code is None:
                available = ", ".join(list_names())
                return f"Rule '{rule_name}' not found. Available rules: {available}"
            return code

        if name == "search_archunit_docs":
            docs = retrieve_with_hyde(arguments["query"], self._client, k=config.RAG_TOP_K)
            return "\n\n---\n\n".join(docs) if docs else "No relevant documentation found."

        if name == "check_java_syntax":
            code = arguments.get("code", "")
            if not _JAVALANG_AVAILABLE:
                return json.dumps({"valid": True, "error": None,
                                   "note": "javalang not installed, skipping validation"})
            try:
                javalang.parse.parse(code)
                return json.dumps({"valid": True, "error": None})
            except Exception as e:
                return json.dumps({"valid": False, "error": str(e)})

        return f"Unknown tool: {name}"

    def generate(
        self,
        design_rule: str,
        file_path: str,
        topic_id: int | None = None,
        project_context: str | None = None,
    ) -> str:
        examples = get_examples(topic_id)
        system_prompt = _SYSTEM_PROMPT_TEMPLATE.format(
            example_test_1=examples[0][1],
            example_test_2=examples[1][1],
        )
        tools = _build_tools()
        user_content = f"Comment: {design_rule}\nFile: {file_path}"
        if project_context:
            user_content += f"\n\nProject context:\n{project_context}"
        messages: list[dict] = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_content},
        ]

        total_input = 0
        total_output = 0

        for _ in range(config.AGENT_MAX_ITERATIONS):
            response = self._client.complete(messages, tools=tools)
            total_input += response.input_tokens
            total_output += response.output_tokens

            messages.append({
                "role": "assistant",
                "content": response.content,
                "tool_calls": [
                    {"id": tc.id, "name": tc.name, "arguments": tc.arguments}
                    for tc in response.tool_calls
                ],
            })

            if not response.has_tool_calls:
                return response.content.strip()

            for tc in response.tool_calls:
                result = self._call_tool(tc.name, tc.arguments)
                messages.append({
                    "role": "tool",
                    "tool_call_id": tc.id,
                    "content": result,
                })

        self.last_input_tokens = total_input
        self.last_output_tokens = total_output

        last_content = next(
            (m.get("content", "") for m in reversed(messages) if m.get("role") == "assistant"),
            "NO_ARCHITECTURAL_TEST_POSSIBLE",
        )
        return (last_content or "NO_ARCHITECTURAL_TEST_POSSIBLE").strip()
