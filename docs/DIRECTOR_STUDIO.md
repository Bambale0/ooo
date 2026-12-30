# Director studio — text Telegram bot

In the existing API cabinet, an administrator with an active partner account can
open **🎬 Режиссёр**. The default rollout is administrator-only;
`TELEGRAM_DIRECTOR_PUBLIC_ENABLED=false` by default. For individual active
partners, set `TELEGRAM_DIRECTOR_ALLOWED_IDS` to a comma-separated list of
exact Telegram user IDs in the private host environment shared by API and
Telegram, then recreate both services on the verified release. This grants
only director access, not administrator privileges or model entitlements.
Remove an ID to revoke the pilot access; existing tenant-owned materials
are retained. Opening for all partners requires a separate rollout decision
and an English localization pass.

- **Моя библиотека**: attach photo, video and MP3/WAV files, then name them.
  An album or multiple files can be named successively. PostgreSQL retains the
  Telegram file handles, category (image/video/audio) and names; files can be
  selected again without resending them. Telegram's Bot API file-download limit
  is 20 MiB; the studio does not claim support for larger input files.
- **Новая видеосцена**: HappyWan, independent Image/Video/Audio numbering in
  each scene, attach from library or upload, replace one slot without changing
  its number, remove, copy a scene, set duration 2–45 s, resolution and ratio.
  The original prompt can be entered in several messages, up to 20,000
  characters; the screen previews it without truncating the actual request.
  New video quotes freeze a provider-visible legend of the selected reference
  names, e.g. `@Image 1 — Max`, `@Audio 1 — voice`, before the original prompt.
  Numbering follows the respective provider arrays. The final prompt including
  this legend must fit 20,000 characters; the source is never truncated.
  **🔇 Очистить аудиорефы** removes all audio slots from the selected draft
  without deleting files from the library, modifying images/video, or changing
  any previously confirmed run. With `TELEGRAM_DIRECTOR_AUDIO_PAD_ENABLED=true`
  newly quoted HappyWan scenes automatically decode MP3/WAV reference audio in
  the credential-free local media service before native admission. Actual
  decoded clips shorter than 2 seconds are extended to 2.4 seconds by trailing
  digital silence in a temporary WAV copy. Clips from 2 to 45 seconds stay
  byte-identical; errors or longer clips stop the scene before provider/charge.
  Original library files are never modified. The quote freezes this behavior
  for the run; disable the flag for new quotes during rollback. Activate only
  after deployment of the reviewed NMA1-capable media service.
  Audio is a native reference, not a promise of
  bit-exact audio overlay.
- **Создать фотореференс**: Nano Banana 2.1 text-to-image or image edit using
  the same library. Successful compatible photo results are sent as original
  documents and added to the owner's library. Video results are sent as video
  when Telegram accepts the file; a signed download is the fallback.
- **Проверить цену** uses the actual partner model pricing. The user must
  explicitly confirm the immutable quote within five minutes; edits invalidate
  old quotes. A second tap cannot create a new paid request. A worker checks
  the price again, uses the existing idempotent native gateway and billing, and
  never resubmits an uncertain request. Delivery retry is separate.
- A partner key without an external webhook is required so private results do
  not leave the cabinet through configured webhooks. All library, draft, queue
  and delivery lookups are scoped by both active partner and Telegram author.
  No public catalogue routes or sharing/feed endpoints were added. Temporary
  signed provider inputs use existing 24-hour cleanup. Result files follow the
  existing media storage policy; durable library entries are Telegram file
  handles, not permanent public URLs.

## Deployment

The director task runs in the existing API lifespan (no Telegram polling), where
the generated image volume and media-probe socket are already mounted. It
claims the durable queue using row locks, while the text bot writes drafts and
explicitly confirmed queue entries. No host topology or new secret is needed.

This is an additive migration (`20261225_director`). Apply the exact merged
release using the protected Production Schema Migration workflow with encrypted
backup and Alembic parity checks, then deploy using verified main CI according
to HOST_AUTODEPLOY.md. The previous application can run with these additional
tables. Do not drop them in a rollback if they contain user materials.

Public SDK/API contracts are unchanged: existing native `happywan` and
`nano-banana-2.1` endpoints and prices are reused, not duplicated. No update
to the public SDK is necessary for this private bot workflow.

## Checks

Relevant pinned .agents skills: telegram-bot-builder, test-driven-development,
verification-before-completion. Local tests use synthetic images and silent WAV,
a mocked Telegram boundary and native provider MockTransport; no paid
production requests. Physical Telegram testing and native paid generation are
not represented by these automated tests.

## Video reference tail selection

Within a video scene choose **✂️ Обрезать видеореференс**, select a numbered
Video slot and enter 2–45 seconds, e.g. 14. The last seconds are stored per
slot, not per library asset; the original stays intact, duplicate slots can
select different tails, and scene output duration is independent. Use
«Использовать целиком» to reset the selection. Changes invalidate previous
quotes, and the unchanged conservative billing estimate still applies. Before
native admission the worker sends the selected copy (never the full original
on crop failure) to the existing signed temporary-input mechanism. Unsupported
or too-short source, timeout, or unavailable cutter stops before generation.

The optional beta flag `TELEGRAM_DIRECTOR_TRIM_ENABLED` defaults to false.
The credential-free isolated media service must support the new NMT1 protocol
and pass the exact container smoke and image scan before flag activation in
both API and Telegram processes. Current NMP1 measurement protocol is unchanged.
Source: self-contained H.264 MP4/MOV up to 20 MiB and five minutes, optional
AAC audio; bounded 45-second output MP4 up to 20 MiB. No new DB migration,
public API/SDK or pricing change. Existing host autodeploy does not replace
the separate media service; coordinate its reviewed immutable image rollout
with the flag.
