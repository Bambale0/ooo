# Standalone public release gate (internal)

Run `python3 export_public.py <new-empty-path>` from this folder. Export uses
a fixed allowlist; never publish this backend, a fork, branch history, the
guarded live_* samples, or private fixtures. Create a fresh repository/commit
from the isolated export only. Run its unit tests and secret scan first.

Suggested slug: neuronych-api-examples. Require owner/account confirmation,
name availability with authorized account, rights to all included files,
and owner approval of license (recommend MIT for original sample code);
add LICENSE only after that decision. Set up repository CI, tag a reviewed
release and verify green runs before linking it from docs. No live paid
smoke, public repo, release tag, or public link is part of this draft.
