"""GithubSettings: the values of googol.properties for the GitHub integration.

Layer 2 (type). The integration is off until ``GITHUB_CLIENT_ID`` and ``GITHUB_CLIENT_SECRET`` are filled in.
"""

from dataclasses import dataclass

from services.common.config.config import Config


@dataclass(frozen=True)
class GithubSettings:
    """The GitHub application, its addresses and the limits of the file search."""

    client_id: str
    client_secret: str
    redirect_uri: str
    authorize_url: str
    token_url: str
    api_url: str
    web_url: str
    api_version: str
    files: int
    timeout: float

    @property
    def enabled(self) -> bool:
        """Tell whether the application's id and secret are set."""
        return self.client_id != "" and self.client_secret != ""

    @classmethod
    def from_config(cls, config: Config) -> "GithubSettings":
        """Read every setting from config.

        Raises:
            KeyError: A key is missing from the file.
            ValueError: A number is not a number.
        """
        return cls(
            client_id=config.get("GITHUB_CLIENT_ID"),
            client_secret=config.get("GITHUB_CLIENT_SECRET"),
            redirect_uri=config.get("GITHUB_REDIRECT_URI"),
            authorize_url=config.get("GITHUB_AUTH_URL"),
            token_url=config.get("GITHUB_TOKEN_URL"),
            api_url=config.get("GITHUB_API_URL").rstrip("/"),
            web_url=config.get("GITHUB_WEB_URL").rstrip("/"),
            api_version=config.get("GITHUB_API_VERSION"),
            files=int(config.get("GITHUB_FILES")),
            timeout=float(config.get("GITHUB_TIMEOUT")),
        )
