"""AiSettings: the values of googol.properties for the AI analysis.

Layer 2 (type). The service is any chat completions API (OpenAI, Ollama, Gemini's compatible endpoint...).
"""

from dataclasses import dataclass

from services.common.config.config import Config


@dataclass(frozen=True)
class AiSettings:
    """The chat completions service and the limits of what is sent and read."""

    enabled: bool
    api_url: str
    api_key: str
    model: str
    max_tokens: int
    timeout: float
    max_results: int
    max_snippet: int

    @classmethod
    def from_config(cls, config: Config) -> "AiSettings":
        """Read every setting from config.

        Raises:
            KeyError: A key is missing from the file.
            ValueError: A number is not a number.
        """
        return cls(
            enabled=config.get("AI_ENABLED").lower() == "true",
            api_url=config.get("AI_API_URL"),
            api_key=config.get("AI_API_KEY"),
            model=config.get("AI_MODEL"),
            max_tokens=int(config.get("AI_MAX_TOKENS")),
            timeout=float(config.get("AI_TIMEOUT")),
            max_results=int(config.get("AI_MAX_RESULTS")),
            max_snippet=int(config.get("AI_MAX_SNIPPET")),
        )
