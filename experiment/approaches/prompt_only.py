from experiment.approaches.base import GenerationApproach
from experiment.approaches.examples import get_examples
from experiment.llm.client import make_client
from shared.prompts import get_test_generation_prompt


def _build_messages(
    design_rule: str,
    file_path: str,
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

    user_content = f"Comment: {design_rule}\nFile: {file_path}"
    if project_context:
        user_content += f"\n\nProject context:\n{project_context}"

    messages.append({"role": "user", "content": user_content})
    return messages


class PromptOnlyApproach(GenerationApproach):
    @property
    def name(self) -> str:
        return "prompt_only"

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
        messages = _build_messages(design_rule, file_path, topic_id, project_context)
        response = self._client.complete(messages)
        self.last_input_tokens = response.input_tokens
        self.last_output_tokens = response.output_tokens
        self.last_cached_tokens = response.cached_tokens
        self.last_reasoning = response.reasoning
        self.last_finish_reason = response.finish_reason
        return response.content.strip()
