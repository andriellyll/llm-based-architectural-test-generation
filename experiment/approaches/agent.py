import json
import os
import re
import subprocess
import tempfile
from pathlib import Path

from experiment import config
from experiment.approaches.base import GenerationApproach
from experiment.approaches.examples import get_examples
from experiment.llm.client import make_client
from experiment.rag.retriever import retrieve_with_hyde
from experiment.rag.archunit_examples import get_code, list_names, NAMES_FOR_TOOL_DESCRIPTION

# JARs downloaded to experiment/lib/ — used as javac classpath for syntax checking
_LIB_DIR = Path(__file__).parent.parent / "lib"
_CLASSPATH = os.pathsep.join(str(p) for p in _LIB_DIR.glob("*.jar")) if _LIB_DIR.exists() else ""

# Prefer Java 21 (Temurin) explicitly; fall back to whatever javac is on PATH
_JAVAC_21 = r"C:\Program Files\Eclipse Adoptium\jdk-21.0.12.101-hotspot\bin\javac.exe"
_JAVAC_CMD = _JAVAC_21 if os.path.exists(_JAVAC_21) else "javac"
_JAVAC_AVAILABLE = bool(_CLASSPATH) and (
    subprocess.run([_JAVAC_CMD, "-version"], capture_output=True).returncode == 0
)

# ---------------------------------------------------------------------------
# Tool definitions (Mistral function-calling format; Anthropic adapter converts)
# ---------------------------------------------------------------------------

def _build_tools() -> list[dict]:
    return [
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
                "name": "search_archunit_docs",
                "description": (
                    "Retrieve relevant excerpts from the ArchUnit documentation using semantic search. "
                    "Use this whenever the example does not fully cover the API methods, fluent chain, "
                    "or constraint type you need — for instance, to find the right ArchUnit method for "
                    "a specific layering rule, dependency direction, annotation check, or class predicate. "
                    "Write a descriptive query targeting the specific ArchUnit concept you are looking for "
                    "(e.g. 'check that classes in service layer do not depend on controller layer', "
                    "'assert method annotated with Bean is in configuration class', "
                    "'verify no class accesses field directly outside its own class')."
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
                "name": "fetch_github_file",
                "description": (
                    "Fetch the source code of a file from the same GitHub repository. "
                    "Use this when you need to inspect a class, interface, or package "
                    "referenced in the comment but not already provided in the project context. "
                    f"Limited to {config.AGENT_MAX_GITHUB_FETCHES} calls per row."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "file_path": {
                            "type": "string",
                            "description": (
                                "Path to the Java file relative to the repository root "
                                "(not relative to src/ or any subdirectory). "
                                "Example: 'api/src/main/java/org/example/MyClass.java'. "
                                "Use the file path already shown in the request as a reference "
                                "for the repo's directory structure."
                            ),
                        }
                    },
                    "required": ["file_path"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "check_java_syntax",
                "description": (
                    "Validate whether a Java code snippet has correct syntax. "
                    "Returns {valid: bool, error: str|null}. "
                    "Call this once after drafting your final test."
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

def _strip_markdown(text: str) -> str:
    """Remove ```java ... ``` or ``` ... ``` fences if the model wrapped its output."""
    text = text.strip()
    match = re.search(r"```(?:java)?\s*\n(.*?)```", text, re.DOTALL)
    if match:
        return match.group(1).strip()
    return text


_SYSTEM_PROMPT_TEMPLATE = """\
You are an expert software architect and test engineer specialized in Java and ArchUnit.

Your task is to generate a single executable ArchUnit test that verifies whether an architectural \
design rule — derived from a code review comment — is satisfied in the codebase.

You will receive:
- A code review comment that may contain suggestions, structural constraints, or design recommendations.
- The file path where the comment was made.
- Optionally: project context (file content and package structure).

IMPORTANT:

Your goal is NOT to implement the suggestion in the comment.

Your goal is to infer the architectural rule expressed by the reviewer and generate an ArchUnit test \
that verifies whether that rule is satisfied.

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
PHASE 1 — Infer the Architectural Rule
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

1. Read the entire review comment before identifying the architectural rule.

2. The comment may:
   - Be phrased as a suggestion, request, or observation.
   - Contain code snippets.
   - Contain quoted previous messages (lines beginning with ">").

3. If the comment contains quoted previous messages:
   - Treat quoted lines only as conversational context.
   - Do NOT infer the rule from quoted text unless the current author explicitly reinforces or agrees with it.
   - Focus on what the current author is asserting.

4. If the comment contains code snippets:
   - Treat them only as examples.
   - Do NOT copy the example.
   - Infer the underlying architectural intent.

5. Distinguish between implementation suggestions and architectural constraints.

Architectural constraints (DO generate a test for these):
- dependency restrictions, package placement, layering rules
- inheritance requirements, interface implementation
- annotation requirements, visibility constraints
- creation or removal of abstractions
- class responsibilities, method or field location
- method invocation restrictions
- structural relationships between software elements

6. Reformulate the review comment as one or more architectural constraints.

The inferred constraint may be system-wide, package-wide, layer-wide, class-specific, or method-specific.
Do NOT assume that architectural rules must be general.
Do NOT generalize the scope of the rule beyond what is directly supported by the review comment.
Preserve specific architectural entities (classes, interfaces, packages) whenever essential.

7. Identify every independent architectural constraint implied by the comment.
   If multiple exist, all of them should be verified.

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
PHASE 2 — Build the ArchUnit Test Using Tools
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

You have access to four tools. Use them in this recommended order:

1. get_archunit_example(rule_name)
   — ALWAYS call this first. Pick the rule name closest to the constraint type and use its code as a starting point.

2. fetch_github_file(file_path) [optional, max {max_github_fetches} calls]
   — Call this if you need to inspect a class, interface, or package mentioned in the comment
     but not already provided in the project context.

3. search_archunit_docs(query) [optional]
   — Call this when the example does not fully cover the API methods or constraint type you need.
   — Write a descriptive query targeting the specific ArchUnit concept (method, predicate, rule type).

4. check_java_syntax(code)
   — Call this once after drafting your final test to confirm it has no syntax errors.
   — If there are errors, fix the code and call it again.

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
OUTPUT RULES
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

After using tools, output ONLY a complete Java test class using JUnit and ArchUnit.

Do NOT include explanations, natural language descriptions, markdown formatting, or any text \
before or after the Java code.

If multiple independent architectural constraints were identified, verify all of them in the same test class.

Only if the comment contains absolutely no structural design information (e.g., a pure style or \
readability remark with no design implication), output the exact string:
NO_ARCHITECTURAL_TEST_POSSIBLE

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
EXAMPLES OF EXPECTED OUTPUT FORMAT
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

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

        if name == "fetch_github_file":
            if self._github_fetches_used >= config.AGENT_MAX_GITHUB_FETCHES:
                return (
                    f"fetch_github_file limit reached ({config.AGENT_MAX_GITHUB_FETCHES} calls). "
                    "Use the project context already provided."
                )
            from experiment.github_context import _file_content, FULL_FILE_LINE_LIMIT
            path = arguments.get("file_path", "").lstrip("/")
            content = _file_content(self._owner, self._repo, path)
            self._github_fetches_used += 1
            if content is None:
                return f"File not found or inaccessible: {path}"
            lines = content.splitlines()
            if len(lines) <= FULL_FILE_LINE_LIMIT:
                return f"```java\n{content}\n```"
            truncated = "\n".join(lines[:FULL_FILE_LINE_LIMIT])
            return (
                f"```java\n{truncated}\n```\n"
                f"[truncated at {FULL_FILE_LINE_LIMIT} lines — {len(lines)} total]"
            )

        if name == "check_java_syntax":
            code = arguments.get("code", "")
            if not _JAVAC_AVAILABLE:
                return json.dumps({"valid": True, "error": None,
                                   "note": "javac not available, skipping validation"})
            # javac requires the filename to match the public class name
            class_match = re.search(r'\bpublic\s+class\s+(\w+)', code)
            class_name = class_match.group(1) if class_match else "ArchTest"
            tmp_dir = tempfile.mkdtemp()
            try:
                src_file = os.path.join(tmp_dir, f"{class_name}.java")
                with open(src_file, "w", encoding="utf-8") as f:
                    f.write(code)
                result = subprocess.run(
                    [_JAVAC_CMD, "-cp", _CLASSPATH, "-nowarn", src_file],
                    capture_output=True, text=True, timeout=15,
                )
                if result.returncode == 0:
                    return json.dumps({"valid": True, "error": None})
                # Strip temp path prefix so errors show relative line refs
                errors = result.stderr.replace(src_file, class_name + ".java").strip()
                return json.dumps({"valid": False, "error": errors})
            except subprocess.TimeoutExpired:
                return json.dumps({"valid": False, "error": "javac timeout"})
            finally:
                import shutil
                shutil.rmtree(tmp_dir, ignore_errors=True)

        return f"Unknown tool: {name}"

    def generate(
        self,
        design_rule: str,
        file_path: str,
        topic_id: int | None = None,
        project_context: str | None = None,
        owner: str = "",
        repo: str = "",
    ) -> str:
        self._owner = owner
        self._repo = repo
        self._github_fetches_used = 0

        examples = get_examples(topic_id)
        system_prompt = _SYSTEM_PROMPT_TEMPLATE.format(
            example_test_1=examples[0][1],
            example_test_2=examples[1][1],
            max_github_fetches=config.AGENT_MAX_GITHUB_FETCHES,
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
        total_cached = 0
        reasoning_parts: list[str] = []

        for iteration in range(config.AGENT_MAX_ITERATIONS):
            # Force first iteration to use a tool so the model doesn't skip straight to NO_ARCHITECTURAL_TEST_POSSIBLE
            tc_choice = "any" if iteration == 0 else None
            response = self._client.complete(messages, tools=tools, tool_choice=tc_choice)
            total_input += response.input_tokens
            total_output += response.output_tokens
            total_cached += response.cached_tokens
            if response.reasoning:
                reasoning_parts.append(response.reasoning)

            self.last_input_tokens = total_input
            self.last_output_tokens = total_output
            self.last_cached_tokens = total_cached
            self.last_reasoning = "\n\n---\n\n".join(reasoning_parts)

            messages.append({
                "role": "assistant",
                "content": response.content,
                "tool_calls": [
                    {"id": tc.id, "name": tc.name, "arguments": tc.arguments}
                    for tc in response.tool_calls
                ],
            })

            if not response.has_tool_calls:
                return _strip_markdown(response.content)

            for tc in response.tool_calls:
                result = self._call_tool(tc.name, tc.arguments)
                messages.append({
                    "role": "tool",
                    "tool_call_id": tc.id,
                    "content": result,
                })

        last_content = next(
            (m.get("content", "") for m in reversed(messages) if m.get("role") == "assistant"),
            "NO_ARCHITECTURAL_TEST_POSSIBLE",
        )
        return _strip_markdown(last_content or "NO_ARCHITECTURAL_TEST_POSSIBLE")
