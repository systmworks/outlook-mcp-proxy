[← Back to README](README.md)

# Changelog

All notable **code changes** to this project - `server.py` and the test suite - in
version order, starting at 0.1. Administrative changes (documentation, README/SETUP.md,
CI/tooling config, LICENSE, dependency pins, changelog maintenance itself, etc.) are
tracked in git commit history only, not here.

## 2026-12-02

### 0.19 - Whole threads open again

**Fixed**
- `read_conversation` failed on every thread with Graph's `InefficientFilter`: it
  sorted by `receivedDateTime` on a query filtered by `conversationId`. It now sorts
  the messages itself, oldest first.
- `read_conversation` returned only Graph's first page (10 messages). It now follows
  every page.

### 0.18 - A restart no longer signs clients out

**Changed**
- Sessions lived only in memory, so every restart or redeploy answered the next
  request with 401 and the client had to reconnect. The client JWT now also carries
  the Microsoft refresh token, encrypted (Fernet, key derived from `JWT_SECRET`).
  The first request after a restart rebuilds its session from it and refreshes the
  access token. Nothing is written to disk. Rotating `JWT_SECRET` still signs every
  client out, as before.

## 2026-10-03

### 0.17 - Report the server version to clients

Prompted by a client session still showing the 0.15 `create_rule` schema after the
server had been upgraded to 0.16, with no way to see which version was running.

**Added**
- `get_profile` now also returns `serverVersion`. It is an existing tool, so it
  works even when a client's cached tool list predates this release.
- `get_version` tool returning `{"version": ...}`.

### 0.16 - Rule tools: category action and word-match conditions

Prompted by converting two Outlook rules that categorize mail by sender and by
recipient address, which `create_rule` could not express.

**Added**
- `create_rule` conditions `sender_contains` (Graph `senderContains`) and
  `recipient_contains` (Graph `recipientContains`), matching Outlook's "sender
  address" and "recipient address" word conditions. `sender_addresses` may now be
  `[]` as long as one condition is given.
- `create_rule` action `categorize` and an `assign_categories` option (usable
  with any action), sent to Graph as `assignCategories`.

### 0.15 - Review pass: reliability, safer retries, rule-tool hardening

**Fixed**
- A transient Microsoft error during an access-token refresh (429, 5xx, a
  non-JSON body, `temporarily_unavailable`/`server_error`) no longer deletes the
  session. `_refresh` raises the new `UpstreamUnavailable` and keeps the session;
  only a definitive grant failure (e.g. `invalid_grant`) still forces re-auth.
- The `/mcp` auth gate now answers 503 for a transient upstream error and 500 for
  an unexpected one, instead of 401, which made clients treat a Microsoft hiccup
  as a lost login.
- `_request_with_retry` no longer retries a 5xx on a non-idempotent method (POST,
  PATCH): the write may already have landed, so `send_email`, `create_rule`,
  `create_folder` etc. could be duplicated. 429 is still retried for every method
  (it was never processed), 5xx is still retried for GET/DELETE, and the Microsoft
  token endpoint opts in via `retry_unsafe=True`.
- Graph error responses keep their code and message in the raised error (e.g. a
  403 naming a missing scope) instead of a bare HTTP status.
- `/authorize` refuses new sign-ins (503) once 500 are pending, bounding memory
  on the public endpoint. `/token` responses now carry `Cache-Control: no-store`
  and `Pragma: no-cache`, and a `redirect_uri` that doesn't match the one used at
  `/authorize` is rejected.
- `max_results` is clamped to 1-1000 on every list/search tool.

**Changed**
- `create_rule` rejects invalid sender addresses and a `display_name` already used
  by another rule; its docstring no longer claims well-known folder names work in a
  rule's `moveToFolder` (use a real folder id). `list_rules` now also returns
  `hasError` and `exceptions`.
- `list_folders` and `count_folders` share one `_walk_folders` helper.
- `get_attachment` returns Graph's base64 as-is instead of decoding and re-encoding.
- Server version (`VERSION`) is logged at startup and reported to MCP clients.
- A `JWT_SECRET` shorter than 32 bytes logs a warning.

**Added**
- `is_html` option on `send_email` (new messages), `create_draft`, `update_draft`.

### 0.14 - Server-side inbox rules

Graph's `mailFolders/inbox/messageRules` runs rules in Exchange on arrival, so a
sender rule with a delete/move action leaves messages unread (marking read is a
separate opt-in action), unlike client-side moves.

**Added**
- `list_rules`, `create_rule`, `delete_rule` tools. `create_rule` matches on
  `fromAddresses`, supports `delete`, `move` and `mark_read_only` actions, and
  only sets `markAsRead` when asked. Sequence defaults to after existing rules.
- New scopes `MailboxSettings.Read` (base) and `MailboxSettings.ReadWrite`
  (write). Existing connections must reconnect to grant them.

## 2026-09-14

### 0.13 - Stop returning full message bodies from write/action tool results

Prompted by noticing `move_message` responses burning tokens on the entire
email body. Graph's `$select` only applies to GET requests - POST/PATCH and
action endpoints like `/move` ignore it and always return the complete
resource, body included, no matter what query params are sent.

**Fixed**
- `move_message`, `mark_as_junk`, `trash_message` - all hit the same `/move`
  action; each now trims Graph's full-message response down to
  `{id, parentFolderId}` in Python via a new `_move_summary()` helper, instead
  of passing the raw response (full HTML body and all) straight through.
- `create_draft`, `update_draft` - same POST/PATCH `$select`-ignoring
  behavior; now trimmed via `_draft_summary()` to
  `{id, subject, to, cc, bodyPreview, parentFolderId}`.
- `update_categories` - PATCH response trimmed to `{id, categories}`; `id` is
  taken from the input `message_id` rather than the response, since a
  category update never changes it (unlike `/move`).

**Added**

`$select` on GET endpoints that had none at all (event objects in particular
carry a lot of Graph metadata plus a full HTML body that list/search callers
never use):
- `list_drafts` - now uses the existing `_MESSAGE_SELECT`.
- `list_calendars` - new `_CALENDAR_SELECT`.
- `list_events`, `search_events` - new `_EVENT_SELECT` (excludes body,
  keeps `bodyPreview`).
- `get_event` - new `_EVENT_DETAIL_SELECT` (`_EVENT_SELECT` plus `body`,
  `recurrence`, `webLink` - this one's a single-item fetch like
  `read_message`, so the extra detail is worth it).

`list_messages` and `search_emails` were already correctly trimmed via
`_MESSAGE_SELECT` (added in 0.12) - no change needed there.

## 2026-09-13

### 0.12 - Add list_messages (folder-scoped message listing)

Prompted by a mailbox tidy-up: `search_emails` only searches the whole mailbox
via Graph's `$search` and cannot be scoped to one folder, so there was no way
to answer "what's actually inside this specific folder" - needed to correctly
classify rogue folders by their real content (topic) rather than guessing
from the folder's name.

**Added**
- `list_messages(folder_id, max_results=20)` - lists messages in one folder
  (id or well-known name like `"inbox"`), newest first, same field shape as
  `search_emails`/`read_conversation`. Extracted the `id,conversationId,
  subject,from,toRecipients,receivedDateTime,bodyPreview,hasAttachments,
  categories,parentFolderId` `$select` string (previously duplicated in both
  of those) into a shared `_MESSAGE_SELECT` constant, now used by all three.

### 0.11 - Trim list_folders payload, add count_folders

Prompted by the token cost of `list_folders(recursive=True)` over a mailbox
with hundreds of subfolders - most of that cost is per-folder fields
(`unreadItemCount`/`totalItemCount`) the caller doesn't use when the actual
goal is just "what's the structure" or "how many folders are there", not
full per-folder detail.

**Added**
- `list_folders(minimal=True)` - trims Graph's `$select` to
  `id,displayName,parentFolderId,childFolderCount`, dropping
  `unreadItemCount`/`totalItemCount`. `displayName` stays selected, so
  `name_contains` is unaffected. Default (`minimal=False`) sends no
  `$select` at all, identical to prior behavior - no regression for
  existing callers.
- `count_folders(parent_folder_id="")` - walks the folder tree server-side
  (same recursive BFS and `depth < 6` guard as `list_folders`) requesting
  only `id,childFolderCount` per folder, and returns just
  `{"total", "depth_reached", "truncated"}` instead of the folder list
  itself. `truncated=True` if the depth guard was hit, so a capped walk is
  never silently reported as a complete count.

## 2026-09-12

### 0.10 - Fourth review pass: bound pagination, fix attachment edge case

A fourth review pass, focused specifically on 0.9's brand-new pagination code
(the part of the codebase least scrutinized by the prior three rounds), found
it had introduced a new class of risk while fixing the old one.

**Fixed**
- `_call_list_all`'s pagination loop had no bound on page count - unlike
  every other loop in this file (`API_RETRY_ATTEMPTS`, `list_folders`'
  `depth < 6` guard). A self-referential or never-terminating
  `@odata.nextLink` (e.g. from a misbehaving proxy/cache) would have hung a
  tool call forever. Added `_MAX_PAGINATION_PAGES` (50) as a hard cap.
- `_call_list_all` silently dropped any caller-supplied `headers` (e.g. a
  `Prefer` header) from page 2 onward - harmless today since its only caller
  passes none, but a latent trap for the next one. `headers` are now resent
  on every page; `params`/other kwargs still only on the first, since
  `@odata.nextLink` already encodes the full query string.
- `get_attachment` treated a missing `contentBytes` (e.g. a
  `referenceAttachment` - a OneDrive link - or certain `itemAttachment`
  types, neither of which carry downloadable bytes at this endpoint) as a
  valid 0-byte download instead of a clear error.

### 0.9 - Fix silent folder-listing truncation beyond one Graph page

Asking "how many folders are in the mailbox" surfaced a real bug: `list_folders()`
(top-level) returned exactly 100 folders, and `list_folders(recursive=True)`
returned exactly 200 - both suspiciously round numbers that turned out to be
truncation artifacts, not real counts.

**Fixed**
- `_list_child_folders` requested Graph with `$top=100` but never followed
  `@odata.nextLink` for further pages, so any single folder (including the
  mailbox root) with more than 100 direct children silently lost the rest -
  with no indication to the caller that more existed. This directly
  undermined the large-mailbox support `list_folders` was built for (0.2):
  the outer 200-item safety cap assumes it's capping a *complete* walk, but
  the per-level fetch was losing folders before that cap even applied.
- Added `_call_list_all()` - follows `@odata.nextLink` until exhausted - and
  switched `_list_child_folders` to use it instead of `_call_list`. Every
  other tool's use of `_call_list` is left unchanged: their `$top`/
  `max_results` is a deliberate page size the caller (the LLM) chose, not an
  accidental truncation to fix.

### 0.8 - Third review pass: alias-binding fix + duplication cleanup

A third review pass (correctness + "does every line pull its weight?")
surfaced one real security gap and confirmed several cleanup opportunities
flagged repeatedly across earlier rounds. Findings were presented to the
user for review before fixing, per instruction.

**Fixed**
- `_authorize` decided `read_only` from the client-echoed OAuth `resource`
  query parameter instead of the server-verified URL path alias already
  available via `req.state.alias`. If a client ever failed to echo
  `resource` correctly, the resulting token got full write scope and a
  `read_only=False` JWT claim - and since that claim (not which alias the
  token was minted for) is what travels with it, presenting the same token
  to the unaliased `/mcp` instead of its own `/work/mcp` bypassed the
  restriction entirely, contradicting this project's documented read-only
  guarantee. `/authorize` now reads `req.state.alias` directly; the
  now-unreachable `_alias_from_resource` helper (and its dead tests) were
  removed.
- `_www_auth_header` crashed with an unhandled `UnicodeEncodeError` if the
  request path contained invalid UTF-8 bytes in the alias segment (a
  surrogate-escaped character from the ASGI server's path decoding). Now
  encodes with `errors="replace"` instead of the default strict mode;
  confirmed h11 still accepts the resulting header bytes.
- `_http_client` is now reset to `None` after `aclose()` in the lifespan
  handler, matching `_client()`'s own "not initialized" contract instead of
  silently handing out a closed client.
- `/authorize` now explicitly rejects a `code_challenge_method` other than
  `S256` with a clear 400, instead of deferring to an opaque `invalid_grant`
  at `/token` - `_pkce_ok` only ever supported S256 to begin with.

**Simplified**
- Added `_call()`/`_call_list()` - a shared "inject auth, retry, raise on
  error status" helper and its collection-returning variant - and rewrote
  every `@mcp.tool` function to use them. Removed the `if status != N:
  raise_for_status()` pattern from 5 write tools entirely: since
  `raise_for_status()` only ever raises on 4xx/5xx regardless of which
  specific success code was expected, and none of those 5 functions called
  `.json()` on the response afterward, the status comparison was pure
  no-op complexity - flagged as duplication in all three review rounds
  without being addressed until now. Net effect: ~20 tool functions
  shortened, `server.py` is 27 lines shorter despite the new fixes' added
  comments, with zero behavior change (all 113 tests pass unchanged).
- `_purge_expired_states` now calls a shared `_purge_ttl(store)` helper
  twice instead of duplicating the same filter/pop loop for `_state_store`
  and `_code_store`.

### 0.7 - Second review pass: four more confirmed fixes + regression tests

A follow-up full-file review (to check whether 0.5/0.6 missed anything) found
four more issues, each confirmed by direct execution before fixing. Also
closed the test-coverage gap 0.5/0.6 left behind - none of their new helpers
or behavior changes had a regression test until now.

**Fixed**
- `READ_ONLY_ALIASES` env parsing filtered tokens *before* stripping slashes,
  not after - a slash-only token (e.g. a stray `/`) passed the filter but
  collapsed to `""` once stripped, silently inserting the empty string into
  the set. Since `""` is also the alias of the *unaliased* connector, a
  malformed `READ_ONLY_ALIASES` value could force the main connector into
  read-only mode. Confirmed directly: `READ_ONLY_ALIASES=work,/` produced
  `frozenset({'', 'work'})` before the fix. Extracted into a standalone
  `_parse_read_only_aliases()` helper that filters on the final value.
- `_auth_callback`'s Microsoft token-exchange and profile-fetch calls now go
  through `_request_with_retry` like every other outbound call in this file
  (they were still using a raw `httpx` call) - a transient 5xx during the
  one-time authorization-code exchange no longer fails the whole login.
- `_parse_retry_after` now rejects non-finite values - `float("inf")` parses
  without error, which would otherwise hang a retry's `asyncio.sleep`
  indefinitely. `_request_with_retry` also caps any Retry-After-derived delay
  at `_MAX_RETRY_DELAY` (60s) as a second layer, since an absurdly large but
  finite value (`"99999999999"`) isn't caught by the finiteness check alone.
- A non-canonical request path like `//mcp` previously matched neither a
  known OAuth path nor the `/mcp`/`/mcp/` auth-gate check, skipping
  bearer-auth validation entirely and falling through to the mounted FastMCP
  app relying solely on downstream routing behavior to not also treat it as
  equivalent. Added `_normalize_path()` (collapses repeated slashes) and
  apply it before alias-splitting and auth-gate matching. Confirmed directly
  that `//mcp` bypassed the auth gate before the fix and is routed through it
  correctly after.

**Added**
- 23 new regression tests covering every fix in 0.5/0.6/0.7 that had none:
  `_enc`, `_escape_search_phrase`, `_escape_odata_literal`, `_build_message`,
  `_normalize_path`, `_parse_read_only_aliases`, `_parse_retry_after`'s
  non-finite rejection, `_request_with_retry` no longer retrying network
  errors, the Retry-After cap, the `_purge_expired_tokens` lock-skip
  behavior, `_auth_callback`'s new retry, and the `$search`/`$filter`
  escaping and id URL-encoding at the tool level.

### 0.6 - Fix confirmed injection, id-encoding, and token-purge race

The three lower-confidence findings from 0.5's review were tested/reproduced
directly (live search against the real mailbox, a Microsoft Learn/GitHub
check on Graph id formats, and a mocked-transport reproduction script) before
fixing, since each turned out to be confirmable rather than merely plausible.

**Fixed**
- `search_emails`, `search_events`, and `read_conversation` now escape their
  input before interpolating into Graph's `$search`/`$filter` parameters.
  Confirmed live: `search_emails("zzznonexistentqueryterm99887")` returned 0
  results, but appending `" OR "a` to that same garbage term returned 5
  unrelated messages - the embedded quote broke out of the intended phrase.
  `$search` values now have embedded `"` stripped; `$filter` string literals
  now double an embedded `'` per the OData escaping convention.
- Every id argument (`message_id`, `folder_id`, `draft_id`, `attachment_id`,
  `event_id`, `calendar_id`) is now URL-encoded (`urllib.parse.quote`) before
  being interpolated into a Graph REST path. Graph message ids are documented
  to sometimes contain `/` - a reserved path delimiter - which would
  otherwise split the request onto an unintended path.
- `_purge_expired_tokens` now skips a session whose refresh lock is currently
  held, instead of popping it regardless. Reproduced the bug directly: a
  concurrent purge (which runs on every incoming request, including
  unrelated ones) could previously pop a session's `_token_store` entry while
  `_refresh` was still awaiting Microsoft's response for it, so the
  refreshed token got written into a dict no longer in the store - the
  session was silently lost even though `_refresh` reported success.

### 0.5 - Code quality review fixes

A full-file code quality review of `server.py` (bugs, dead code, inefficient
loops) surfaced several issues; the ones confirmed with high confidence were
fixed directly.

**Fixed**
- `_request_with_retry` no longer retries on network-level errors (timeouts,
  connection resets) - only on a definite retryable HTTP status (429/5xx).
  A network error left it ambiguous whether a non-idempotent write (e.g.
  `send_email`'s `/sendMail` POST) had already landed server-side before the
  retry fired a second, possibly duplicate, request.
- `_refresh`'s call to Microsoft's token endpoint now goes through
  `_request_with_retry` too, instead of a bare `httpx` call - a single
  transient 5xx from Microsoft during a routine access-token refresh no
  longer forces the session into a full re-auth.
- `_request_with_retry` now parses `Retry-After` as either form RFC 7231
  allows (delay-seconds or an HTTP-date), instead of only the delay-seconds
  form - an HTTP-date value used to fail `float()` parsing and silently fall
  back to the much shorter default delay.
- Every read tool's Graph GET call now goes through `_request_with_retry` as
  well (previously only write tools did) - a transient 429/503 while listing
  folders or searching mail used to fail the call outright with no recovery,
  even though reads are idempotent and the safer half to retry.
- `list_folders(recursive=True)` now fetches each depth level's sibling
  folders concurrently via `asyncio.gather` instead of one at a time -
  matters most on the 385-folder mailbox that motivated this feature (0.2).
- `send_email`, `create_draft`, and `update_draft` now share one
  `_build_message()` helper instead of each rebuilding an identical
  subject/body/toRecipients/cc dict.
- Removed the `_user_email` ContextVar - it was set on every authenticated
  request but never read anywhere.

**Flagged, not fixed yet** (lower-confidence findings at the time - correctness
concerns that needed testing/reproduction before a direct fix was warranted):
unescaped input interpolated into Graph's `$filter`/`$search` OData
parameters; folder/message/draft/attachment ids interpolated unescaped into
REST URL paths; and a narrow-window race where `_purge_expired_tokens` can
pop a session's token entry while `_refresh` is still awaiting Microsoft's
response for it. All three were confirmed and fixed in 0.6 below.

### 0.4 - Confirm move_folder id behavior

Live-tested against the real mailbox: created a throwaway top-level folder,
moved it under Inbox, and compared ids. The returned `id` was identical
before and after the move - only `parentFolderId` changed.

**Changed**
- `move_folder` docstring now states as fact that a moved folder keeps its
  original id, rather than flagging it as unconfirmed.

### 0.3 - Add move_folder

Requested after live use surfaced the need to re-parent folders (e.g. moving
a "Lot NN" folder that had ended up at the mailbox root back under Inbox).
Graph supports this via the same `move` action shape as `move_message`
(`POST /me/mailFolders/{id}/move`, `{"destinationId": ...}`), using the same
`Mail.ReadWrite` scope already requested - no new OAuth consent needed.

**Added**
- `move_folder(folder_id, destination_folder_id)` - behind `_require_write()`,
  same as every other write tool. Unlike `move_message`, Graph's own docs
  don't state whether the folder keeps its id or gets a new one on move;
  flagged in the docstring as unconfirmed pending real-world verification.

### 0.2 - Fix list_folders for large mailboxes

Live testing against a real mailbox organized into hundreds of per-property
subfolders (385 folders total) found `list_folders()` exceeding the calling
session's output limit - it was the one list tool in this codebase with no
size cap at all, always walking the entire folder tree.

**Changed**
- `list_folders()` now defaults to top-level folders only, instead of
  recursively walking the whole tree.
- Added `parent_folder_id` (list one folder's immediate children - drill down
  one level at a time) and `recursive` (opt into the old whole-tree walk,
  from `parent_folder_id` or the root) parameters.
- Added `name_contains` (case-insensitive substring filter on `displayName`),
  most useful paired with `recursive=True` to search the whole tree by name in
  one call rather than walking down level by level.
- Added a hard 200-item cap on the result regardless of the above, as a
  last-resort guard against ever exceeding the calling session's output
  budget again.

### 0.1 - Initial implementation

Sibling project to [gmail-mcp-proxy](https://github.com/systmworks/gmail-mcp-proxy),
adapted to Microsoft Graph and the Microsoft identity platform for personal (consumers
tenant) Outlook.com accounts.

- OAuth: dual-role server (AS toward Claude, client toward Microsoft's
  `consumers`-tenant v2.0 endpoint only - never `/common` or `/organizations`), PKCE
  required on both legs, redirect_uri allowlist, in-memory session store, per-session
  refresh locking, refresh-token rotation handling (Microsoft rotates on every use,
  unlike Google's more static tokens).
- Mail tools: `get_profile`, `search_emails`, `read_message`, `read_conversation`,
  `get_attachment`, `send_email`, `create_draft`, `list_drafts`, `send_draft`,
  `update_draft`, `delete_draft`.
- Folder/category tools (Outlook's split analog to Gmail labels):
  `list_folders`, `create_folder`, `update_folder`, `delete_folder`,
  `list_categories`, `update_categories`, `move_message`, `mark_as_junk`,
  `trash_message`.
- Calendar tools (read-only in this version): `list_calendars`, `list_events`
  (via Graph's `calendarView` for correct recurrence expansion), `search_events`,
  `get_event`.
- Deliberately deferred: Contacts (Graph makes this easy; the Gmail project never had
  it either), Calendar write (create/update/delete events, accept/decline, free/busy,
  `findMeetingTimes` - all natively easy on Graph, out of scope for this version).
- Test suite: pytest + `respx`-mocked Graph API, no live credentials. Covers PKCE,
  alias parsing, the consumers-tenant-only OAuth requirement, refresh-token rotation,
  `Retry-After` handling, read-only enforcement, `move_message`'s new-id semantics, and
  `update_categories`'s read-modify-write merge.
