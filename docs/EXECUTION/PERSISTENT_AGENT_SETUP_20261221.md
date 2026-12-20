# Persistent Claude onboarding — 2026-12-21

Baseline: de9c37db6ab56645c4e4bd0fd61b04b187197836.
Skills: documentation, test-driven-development, verification-before-completion
(.agents e4a2e491647fb9d88a61e50f1f05f5059235f09f).

Observed user failure: Windows Claude Desktop and Claude Code are separate apps.
The prior CLI guide only set process-scoped variables; opening a new process or
Start menu shortcut loses them. The regular Desktop login rejects third-party
credentials.

Acceptance: automatic install when CLI missing; preserve settings and back up
prior config; one local hidden key entry; restart-safe credential helper;
public model selection; downloaded Windows launcher, POSIX setup and Desktop
import profile; no key in browser, command history, downloaded artifact, or API
response; no paid probes. Desktop still requires its official import/key UI.

Implementation: Windows current-user DPAPI + native apiKeyHelper, POSIX private
0600 local credential file (not encrypted; Python 3 required), exact endpoint
guard, no changes to approval/permission modes. Client settings and higher
priority organizational/project policies can affect behavior. Strict native API
and SDK idempotency contracts are unchanged.

Verification: two isolated render regressions passed after expected red
(assertion missing win installer); PowerShell parser and Bash syntax checks
passed. Existing Windows settings and repeated setup validated using synthetic
key and mocked DPAPI (sandbox Windows profile cannot use DPAPI). Actual helper
refused an alternate endpoint; real-user DPAPI and paid client E2E not verified.
No paid API call or laptop configuration changes performed.
