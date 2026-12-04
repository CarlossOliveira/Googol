"""OAuthError: the OAuth 2.0 token exchange did not give a token.

Layer 1 (common).
"""


class OAuthError(Exception):
    """The provider refused the code, answered something unexpected, or could not be reached."""
