from experiment.approaches.base import GenerationApproach
from experiment.approaches.examples import get_examples
from experiment.llm.client import make_client
from experiment.rag.retriever import retrieve
from shared.prompts import get_test_generation_prompt


def _build_messages(
    design_rule: str,
    file_path: str,
    docs: list[str],
    topic_id: int | None,
    project_context: str | None,
) -> list[dict]:
    examples = get_examples(topic_id)
    messages = [{"role": "system", "content": get_test_generation_prompt()}]

    for example_rule, example_test in examples:
        messages.append({
            "role": "user",
            "content": f"Comment: {example_rule}\nFile: (example)",
        })
        messages.append({"role": "assistant", "content": example_test})

    docs_text = "\n\n---\n\n".join(docs) if docs else "No documentation retrieved."
    user_content = f"Comment: {design_rule}\nFile: {file_path}"
    if project_context:
        user_content += f"\n\nProject context:\n{project_context}"
    user_content += f"\n\nDocumentation:\n{docs_text}"

    messages.append({"role": "user", "content": user_content})
    return messages


class RAGApproach(GenerationApproach):
    @property
    def name(self) -> str:
        return "rag"

    def __init__(self):
        self._client = make_client()

    def generate(
        self,
        design_rule: str,
        file_path: str,
        topic_id: int | None = None,
        project_context: str | None = None,
        owner: str = "",
        repo: str = "",
    ) -> str:
        from experiment import config
        docs = retrieve(design_rule, k=config.RAG_TOP_K)
        messages = _build_messages(design_rule, file_path, docs, topic_id, project_context)
        response = self._client.complete(messages)
        self.last_input_tokens = response.input_tokens
        self.last_output_tokens = response.output_tokens
        self.last_cached_tokens = response.cached_tokens
        self.last_reasoning = response.reasoning
        self.last_finish_reason = response.finish_reason
        return response.content.strip()
