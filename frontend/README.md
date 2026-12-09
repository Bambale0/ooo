# Editorial API cabinet

Next.js static App Router export. All account data is read from the same-origin
FastAPI session endpoint `GET /cabinet/integration-data`. No machine keys are
sent to React. The existing server-rendered cabinet owns billing, access checks,
generation, documents and authentication. The integration list and model profile, overview, analytics, request history, ledger, account-visible model tariffs, keys, settings, billing, referrals, notifications and the playground use native React views. Other workflows retain the existing server-rendered pages until parity is verified. The read-only workspace projection is session-scoped and represents money as exact decimal strings. The classic fallback is available with ui=classic. Public model cards open the React playground with the selected model when the packaged application is available; the classic inline form is reserved for missing-build fallback.

Build with Node 22: `npm ci && npm run build && npm run typecheck`.
Browser tests: `npx playwright install chromium && npm test`.
The static build runs under `/cabinet-ui/`. It must be deployed with the Python
application; standalone hosting is not supported. The classic integration view
remains available using `/cabinet?section=integration&ui=classic`.

Do not merge without a committed npm lockfile, a passing vulnerability audit,
browser checks and the repository's existing full CI. No paid provider calls are
made by browser smoke tests.


## Site-wide visual system

`app/api/static/cult.css` is the shared theme for FastAPI's public, authentication
and cabinet templates, including the contract-driven playground, all transactional
forms, and the classic integration fallback. React owns integration, workspace, tariff catalog, key management, settings, billing, referrals, notifications and playground;
remaining workflows retain their classic implementations. Mutations use existing session-bound POST endpoints. Both use the same Cult palette and typefaces.
The Docker build packages Latin and Cyrillic OFL-licensed Fontsource fonts.
The external docs host loads the theme from the API origin; only public font
assets receive non-credentialed cross-origin access.

The backend pytest suite captures isolated test-account HTML for 34 page variants.
The required CI job replays those rendered pages and the real contract catalogue
in Chromium at 1440px and 390px. This checks typography, palette, overflow and
the disabled paid request control. It does not submit real paid requests.

## Cinematic motion edition

The public FastAPI templates use first-party `motion.css`, `motion.js` and approved WebP/MP4 assets packaged into the existing image. Motion is progressive enhancement, and the native page remains navigable with JS disabled. The hero plays once, the transformation follows scroll in either direction and the chrome loop plays only in view. User pause, reduced-motion, narrow screens and data saving prevent automatic playback; the static poster/portrait remains. The page never starts an inference request. The audio artwork is archived for future use and does not advertise an unsupported audio model. Production media are served only from an explicit allowlist with HTTP byte ranges. Existing theme checks plus motion-specific Chromium tests are mandatory before release.


## Telegram API Studio opening

In Telegram, the native chat menu and the explicit `/app` reply open
`/cabinet-ui/telegram/`; the bot home message does not advertise another launcher.
A fresh Telegram WebView shows the public opening shell while Telegram's SDK
provides signed launch data to the Telegram-only session endpoint. It issues the
existing secure session only after a same-origin challenge, verification and an
active linked partner; a Redis transaction consumes each proof once. Private
workspace requests start only after that session is confirmed. The Telegram
fallback retains the existing signed Login Widget at `/cabinet-ui/telegram/login/`.
The normal `/cabinet-ui/` entry does not load the Studio opening or Studio styles.

The Telegram page imports the opening gate; the dashboard, motion libraries,
and existing workspace are loaded asynchronously while the opening plays.
The reveal requires both the media `ended` event (or an explicit recovery for
media errors, autoplay restrictions, or reduced motion) and a settled initial
session projection. A successfully ended video stays on its last frame while
the backend responds. No normal playback duration cap is used.
Internal studio links use History API navigation and do not replay the opening.
A full reload plays it again; classic document navigation from the studio and
browser history traversal skip replay.

The only permitted opening is the owner-uploaded original at
`app/api/static/studio-opening.mp4` (served at `/ui/studio-opening.mp4`).
Expected original: 12,205,718 bytes, SHA-256
`6705c69269321a7e98f51bcad4865e26ddd796b41dc484cece0895bda72539f3`.
The original binary is committed; the integrity test deliberately blocks
release if it is missing or changed. No alternate video or poster is used.
Verify real
playback, duration, buffering, and visual fidelity on Chromium and iOS/WebKit;
the opening regression tests simulate media events and do not prove decoding.
No billing, generation, API-key or login-verification contracts are changed.


### Studio mobile shell

Telegram opens the overview by default, with account-derived balance and quick
links; explicit integration/model deep links preserve their meaning. The mobile
tab bar is Studio-only, reserves safe-area space and retains all existing menu
sections. Top-up, model playground and key-refresh actions stay on the
Telegram route without re-running the opening. The ordinary browser entry
retains document navigation. Existing POST forms and provider/payment contracts
are not altered.
