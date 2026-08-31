from abc import ABC, abstractmethod


class GenerationApproach(ABC):
    @property
    @abstractmethod
    def name(self) -> str: ...

    @abstractmethod
    def generate(
        self,
        design_rule: str,
        file_path: str,
        topic_id: int | None = None,
        project_context: str | None = None,
        owner: str = "",
        repo: str = "",
    ) -> str:
        """Return generated ArchUnit Java test or the string NO_ARCHITECTURAL_TEST_POSSIBLE."""
        ...
