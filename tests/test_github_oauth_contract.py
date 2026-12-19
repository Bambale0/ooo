import unittest
from urllib.parse import parse_qs, urlsplit

import httpx

from app.dashboard.github_oauth import GitHubOAuth, GitHubOAuthError


class GitHubOAuthContractTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.oauth = GitHubOAuth(
            "test-client",
            "test-secret",
            "https://api.example.com/cabinet/github/callback",
            "https://api.example.com",
        )

    def test_authorize_uses_public_profile_scope_and_pkce(self):
        url = urlsplit(self.oauth.authorization_url("s" * 43, "a" * 43))
        query = parse_qs(url.query)
        self.assertEqual((url.hostname, url.path), ("github.com", "/login/oauth/authorize"))
        self.assertEqual(query["scope"], ["read:user"])
        self.assertEqual(query["code_challenge_method"], ["S256"])
        self.assertEqual(query["code_challenge"], ["ZtNPunH49FD35FWYhT5Tv8I7vRKQJ8uxMaL0_9eHjNA"])
        self.assertNotIn("test-secret", url.query)

    def test_callback_url_is_exact(self):
        with self.assertRaises(ValueError):
            GitHubOAuth(
                "test-client", "test-secret",
                "https://other.example.com/cabinet/github/callback",
                "https://api.example.com",
            )

    async def test_token_stays_server_side_and_identity_is_immutable_numeric_id(self):
        calls = []

        def upstream(request):
            calls.append(request)
            if request.method == "POST":
                data = parse_qs(request.content.decode())
                self.assertEqual(str(request.url), "https://github.com/login/oauth/access_token")
                self.assertEqual(data["code_verifier"], ["a" * 43])
                return httpx.Response(200, json={
                    "access_token": "fixture-oauth-token", "token_type": "bearer", "scope": "read:user",
                })
            self.assertEqual(str(request.url), "https://api.github.com/user")
            self.assertEqual(request.headers["Authorization"], "Bearer fixture-oauth-token")
            return httpx.Response(200, json={"id": 713, "login": "renamed", "email": None})

        async with httpx.AsyncClient(transport=httpx.MockTransport(upstream)) as client:
            self.assertEqual(await self.oauth.subject(client, "test-code", "a" * 43), "713")
        self.assertEqual(len(calls), 2)

    async def test_overprivileged_grant_is_not_used(self):
        def upstream(request):
            self.assertEqual(request.method, "POST")
            return httpx.Response(200, json={
                "access_token": "fixture-oauth-token", "token_type": "bearer", "scope": "read:user,repo",
            })

        async with httpx.AsyncClient(transport=httpx.MockTransport(upstream)) as client:
            with self.assertRaises(GitHubOAuthError):
                await self.oauth.subject(client, "test-code", "a" * 43)

    async def test_provider_redirect_is_not_followed_even_if_client_allows_it(self):
        def upstream(request):
            self.assertEqual(request.url.host, "github.com")
            return httpx.Response(302, headers={"location": "https://example.net/"})

        async with httpx.AsyncClient(
            transport=httpx.MockTransport(upstream), follow_redirects=True
        ) as client:
            with self.assertRaises(GitHubOAuthError):
                await self.oauth.subject(client, "test-code", "a" * 43)

    async def test_login_or_email_is_never_an_identity_fallback(self):
        def upstream(request):
            if request.method == "POST":
                return httpx.Response(200, json={
                    "access_token": "fixture-oauth-token", "token_type": "bearer", "scope": "read:user",
                })
            return httpx.Response(200, json={"id": True, "login": "fixture", "email": "fixture@example.com"})

        async with httpx.AsyncClient(transport=httpx.MockTransport(upstream)) as client:
            with self.assertRaises(GitHubOAuthError):
                await self.oauth.subject(client, "test-code", "a" * 43)
