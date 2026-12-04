"""OAuthClient: the OAuth 2.0 authorization code flow, step by step, for any provider.

Layer 1 (common). Step 1: send the user to ``authorize_url(state)``. Step 2: the provider sends the user back with
``code`` and the same ``state``; the caller checks the state and calls ``exchange_code(code)`` to get the access token.
"""

import json
from urllib.parse import urlencode

from web.common.oauth.oauth_error import OAuthError
from web.common.rest.rest_client import RestClient
from web.common.rest.rest_error import RestError


class OAuthClient:
    """The two calls of the authorization code flow."""

    def __init__(
        self,
        rest: RestClient,
        client_id: str,
        client_secret: str,
        authorize_url: str,
        token_url: str,
        redirect_uri: str,
    ) -> None:
        """Keep the application's identity and the provider's addresses.

        Args:
            rest (RestClient): Makes the token call.
            client_id (str): The application's id at the provider.
            client_secret (str): Its secret. It only goes to the token address, never to the browser.
            authorize_url (str): Where the user is sent to allow the access.
            token_url (str): Where the code is exchanged for a token.
            redirect_uri (str): Where the provider sends the user back (registered at the provider).
        """
        self.rest = rest
        self.client_id = client_id
        self.client_secret = client_secret
        self.authorize_address = authorize_url
        self.token_url = token_url
        self.redirect_uri = redirect_uri

    def authorize_url(self, state: str, scope: str = "") -> str:
        """Return the address to send the user to.

        Args:
            state (str): A random value the caller keeps and compares when the user comes back (against forged calls).
            scope (str): The access asked for (empty: only what is public).
        """
        params = {
            "response_type": "code",
            "client_id": self.client_id,
            "redirect_uri": self.redirect_uri,
            "state": state,
        }
        if scope != "":
            params["scope"] = scope
        return self.authorize_address + "?" + urlencode(params)

    def exchange_code(self, code: str) -> str:
        """Trade the code for an access token.

        Returns:
            str: The token.

        Raises:
            OAuthError: The provider could not be reached, refused the code, or sent no token.
        """
        form = {
            "grant_type": "authorization_code",
            "client_id": self.client_id,
            "client_secret": self.client_secret,
            "code": code,
            "redirect_uri": self.redirect_uri,
        }
        try:
            answer = self.rest.request("POST", self.token_url, headers={"Accept": "application/json"}, form=form)
        except RestError as error:
            raise OAuthError("token call failed: %s" % error) from error
        if answer.status != 200:
            raise OAuthError("the token address answered %d" % answer.status)
        try:
            data = json.loads(answer.text)
        except ValueError as error:
            raise OAuthError("the token answer is not JSON") from error
        if not isinstance(data, dict):
            raise OAuthError("the token answer is not an object")
        if "error" in data:
            raise OAuthError("the provider refused: %s" % data["error"])
        token = data.get("access_token")
        if not isinstance(token, str) or token == "":
            raise OAuthError("the token answer has no access_token")
        return token
