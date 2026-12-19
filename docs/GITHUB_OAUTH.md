# GitHub OAuth foundation (#264)

This slice implements and tests only the GitHub-hosted authorization URL and
server-side exchange for a verified numeric GitHub user ID. No route is enabled,
no app is registered, and existing authentication is unchanged.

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
- Use `PartnerIdentity(provider="github", subject=<verified numeric ID>)` and
  the existing transactional signup/consent activation flow. Never merge by
  email, reseed keys, or change balances. Explicit authenticated account
  linking is a separate step, after fresh authentication; absent GitHub email
  is not a failure. Preserve locale and independently validated referral
  context through signup.
- Verify denial, expiry, callback replay/parallelism, token timeout, unknown and
  blocked identities, current legal consent, malicious return paths, and
  linking collisions before enabling the flag. After mocked tests pass, run an
  end-to-end staging browser login with a dedicated test account.
