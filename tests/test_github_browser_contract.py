import types
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import httpx
from fastapi import FastAPI
from fastapi.responses import PlainTextResponse

from app.dashboard import github_login

_ORIGIN = "https://api.example.com"


class GitHubBrowserContractTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        app = FastAPI()
        app.include_router(github_login.router)
        self.client = await httpx.AsyncClient(
            base_url=_ORIGIN, transport=httpx.ASGITransport(app=app),
        ).__aenter__()
        self.addAsyncCleanup(self.client.aclose)
        self.settings = types.SimpleNamespace(
            public_api_base_url=_ORIGIN,
            github_oauth_enabled=True,
            github_client_id="fixture-client",
            github_client_secret=types.SimpleNamespace(get_secret_value=lambda: "fixture-secret"),
            github_callback_url=_ORIGIN + "/cabinet/github/callback",
        )
        self.state = {}
        self.logins = []
        self.login_languages = []

        async def save(state, browser, flow):
            self.state[state, browser] = flow

        async def take(state, browser):
            return self.state.pop((state, browser), None)

        async def identity(_, client, code, verifier):
            self.assertEqual(code, "fixture-code")
            self.assertEqual(len(verifier), 43)
            return "713"

        async def login(db, subject, *, model, language):
            self.logins.append(subject)
            self.login_languages.append(language)
            return PlainTextResponse("verified")

        context = patch.multiple(
            github_login,
            get_settings=lambda: self.settings,
            _login_cookie=lambda request: request.cookies.get("test-login", ""),
            _save=save, _take=take, _login=login,
        )
        context.start()
        self.addCleanup(context.stop)
        context = patch.object(github_login.GitHubOAuth, "subject", identity)
        context.start()
        self.addCleanup(context.stop)
        self.client.cookies.set("test-login", "l" * 43)

    async def start(self, *, origin=_ORIGIN, csrf="l" * 43):
        return await self.client.post(
            "/cabinet/github/start", headers={"Origin": origin}, data={"csrf": csrf},
        )

    async def test_disabled_or_partial_configuration_has_no_redirect(self):
        self.settings.github_oauth_enabled = False
        self.assertEqual((await self.start()).status_code, 404)
        self.settings.github_oauth_enabled = True
        self.settings.github_client_secret = None
        self.assertEqual((await self.start()).status_code, 404)
        self.assertEqual(self.state, {})

    async def test_origin_and_login_csrf_are_checked_before_state_is_stored(self):
        self.assertEqual((await self.start(origin="https://elsewhere.example")).status_code, 403)
        self.assertEqual((await self.start(csrf="m" * 43)).status_code, 403)
        self.assertEqual(self.state, {})

    async def test_callback_is_bound_to_browser_and_consumed_once(self):
        start = await self.start()
        self.assertEqual(start.status_code, 303)
        cookies = start.headers["set-cookie"]
        self.assertIn("HttpOnly", cookies)
        self.assertIn("Secure", cookies)
        self.assertIn("SameSite=lax", cookies)
        state = parse_qs(urlsplit(start.headers["location"]).query)["state"][0]
        params = {"state": state, "code": "fixture-code"}
        wrong = await self.client.get(
            "/cabinet/github/callback", params=params,
            headers={"Cookie": github_login._COOKIE + "=" + "x" * 43},
        )
        self.assertEqual(wrong.status_code, 403)
        good = await self.client.get("/cabinet/github/callback", params=params)
        self.assertEqual((good.status_code, good.text), (200, "verified"))
        self.assertIn("Max-Age=0", good.headers["set-cookie"])
        replay = await self.client.get(
            "/cabinet/github/callback", params=params,
            headers={"Cookie": start.headers["set-cookie"].split(";")[0]},
        )
        self.assertEqual(replay.status_code, 403)
        self.assertEqual(self.logins, ["713"])
        self.assertEqual(self.login_languages, ["ru"])

    async def test_denial_consumes_state_without_logging_in(self):
        start = await self.start()
        state = parse_qs(urlsplit(start.headers["location"]).query)["state"][0]
        response = await self.client.get(
            "/cabinet/github/callback", params={"state": state, "error": "access_denied"},
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.state, {})
        self.assertEqual(self.logins, [])
