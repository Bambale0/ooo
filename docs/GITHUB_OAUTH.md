# GitHub OAuth foundation (#264)

This slice includes the GitHub-hosted authorization URL, server-side exchange,
and browser-bound start/callback routes. The routes return 404 by default; they
can only sign in a verified GitHub identity already linked to an active partner.
No app is registered, no login button is present, and existing authentication
is unchanged.

Configuration (disabled unless all settings are valid): `GITHUB_OAUTH_ENABLED`
(default `false`), `GITHUB_CLIENT_ID`, `GITHUB_CLIENT_SECRET`, and
`GITHUB_CALLBACK_URL`. Keep the flag off outside isolated integration testing
until the schema and registration gates below are met.

[GitHub OAuth web flow](https://docs.github.com/en/apps/oauth-apps/building-oauth-apps/authorizing-oauth-apps)

## Integration and rollout gates

- Create a dedicated, owner-authorized OAuth app per staging/production host.
  Use the exact same-origin HTTPS `/cabinet/github/callback` redirect URI.
  Keep client secret server-side, opt-in and disabled by default; check that
  partial config fails closed before showing a login button.
- Start a fresh S256 verifier on each visit. Reuse the cabinet's browser-bound
  one-time Redis flow pattern, with a separate GitHub namespace/cookie and
  short TTL; consume state before exchanging a callback code, and fail closed
  when Redis is unavailable. The transport's format checks are not a state
  check. Refuse external return destinations.
- Call GitHub with `read:user` only. Exchange the code and verify `GET /user`
  on fixed provider hosts without redirects. Do not fetch email or retain
  GitHub tokens. Identify the user only by the verified numeric ID, never by
  username or email.
- The current DB check accepts only Yandex identities and pending applications
  accept only Telegram/Yandex. An additive migration and signup integration are
  still required. Use `PartnerIdentity(provider="github", subject=<verified numeric ID>)` and
  the existing transactional signup/consent activation flow. Never merge by
  email, reseed keys, or change balances. Explicit authenticated account
  linking is a separate step, after fresh authentication; absent GitHub email
  is not a failure. Preserve locale and independently validated referral
  context through signup.
- Verify denial, expiry, callback replay/parallelism, token timeout, unknown and
  blocked identities, current legal consent, malicious return paths, and
  linking collisions before enabling the flag. After mocked tests pass, run an
  end-to-end staging browser login with a dedicated test account.
