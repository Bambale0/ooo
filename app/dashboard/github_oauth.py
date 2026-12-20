"""GitHub OAuth transport for #264, not registered with any HTTP route.

Callers must validate and consume a browser-bound state before exchanging a
code. This module does not store tokens, create sessions, or link accounts.
"""

import base64
import hashlib
import re
from dataclasses import dataclass, field
from urllib.parse import urlencode, urlsplit

import httpx

CALLBACK_PATH = "/cabinet/github/callback"
_AUTHORIZE = "https://github.com/login/oauth/authorize"
_TOKEN = "https://github.com/login/oauth/access_token"
_USER = "https://api.github.com/user"
_SCOPE = "read:user"


class GitHubOAuthError(RuntimeError):
    """Sanitized upstream failure, safe to map to a generic login error."""


@dataclass(frozen=True)
class GitHubOAuth:
    client_id: str
    client_secret: str = field(repr=False)
    callback_url: str
    public_base_url: str

    def __post_init__(self) -> None:
        public = urlsplit(self.public_base_url)
        if (
            not re.fullmatch(r"[a-zA-Z0-9._-]{1,128}", self.client_id)
            or not re.fullmatch(r"[a-zA-Z0-9._-]{1,512}", self.client_secret)
            or public.scheme != "https"
            or not public.hostname
            or public.username is not None
            or public.password is not None
            or public.path not in ("", "/")
            or self.callback_url != f"https://{public.netloc}{CALLBACK_PATH}"
            or self.public_base_url not in (f"https://{public.netloc}", f"https://{public.netloc}/")
            or self.callback_url != self.callback_url.strip()
        ):
            raise ValueError("Invalid GitHub OAuth configuration")

    def authorization_url(self, state: str, verifier: str, *, choose_account: bool = False) -> str:
        if not re.fullmatch(r"[A-Za-z0-9_-]{43,128}", state):
            raise ValueError("Invalid GitHub OAuth state")
        self._validate_verifier(verifier)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest())
        return _AUTHORIZE + "?" + urlencode({
            "client_id": self.client_id,
            "redirect_uri": self.callback_url,
            "scope": _SCOPE,
            "state": state,
            "code_challenge": challenge.decode("ascii").rstrip("="),
            "code_challenge_method": "S256",
            **({"prompt": "select_account"} if choose_account else {}),
        })

    @staticmethod
    def _validate_verifier(verifier: str) -> None:
        if not re.fullmatch(r"[A-Za-z0-9._~-]{43,128}", verifier):
            raise ValueError("Invalid GitHub OAuth verifier")

    async def subject(self, client: httpx.AsyncClient, code: str, verifier: str) -> str:
        self._validate_verifier(verifier)
        if not re.fullmatch(r"[A-Za-z0-9._~-]{1,512}", code):
            raise ValueError("Invalid GitHub OAuth code")
        try:
            token = await client.post(
                _TOKEN,
                data={
                    "client_id": self.client_id,
                    "client_secret": self.client_secret,
                    "code": code,
                    "redirect_uri": self.callback_url,
                    "code_verifier": verifier,
                },
                headers={"Accept": "application/json"},
                timeout=10,
                follow_redirects=False,
            )
            token.raise_for_status()
            grant = token.json()
            if not isinstance(grant, dict) or grant.get("error") or grant.get("scope") != _SCOPE:
                raise ValueError
            kind, access = grant.get("token_type"), grant.get("access_token")
            if (
                not isinstance(kind, str)
                or kind.lower() != "bearer"
                or not isinstance(access, str)
                or not re.fullmatch(r"[A-Za-z0-9._~-]{1,8192}", access)
            ):
                raise ValueError
            profile = await client.get(
                _USER,
                headers={"Accept": "application/vnd.github+json", "Authorization": "Bearer " + access},
                timeout=10,
                follow_redirects=False,
            )
            profile.raise_for_status()
            data = profile.json()
            user_id = data.get("id") if isinstance(data, dict) else None
            if type(user_id) is not int or not 1 <= user_id <= 2**63 - 1:
                raise ValueError
            return str(user_id)
        except (httpx.HTTPError, ValueError):
            raise GitHubOAuthError("GitHub identity verification unavailable") from None
