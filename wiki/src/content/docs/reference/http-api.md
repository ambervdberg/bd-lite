---
title: HTTP API
description: Call the bd-lite server over HTTP. A first request, the rules for a write, the errors you will meet, and each route with its fields.
---

The `bd` client and the board both talk to the server over this API. Use it from a tool that should not start a `bd` process for each call. On one machine it needs no key and no setup beyond a running server.

## A first call

The server listens on `http://127.0.0.1:8790` unless you gave it another port. List the repos it knows:

```bash
curl http://127.0.0.1:8790/api/repos
```

```json
[{"name": "demo", "prefix": "dm"}]
```

A repo's name is the folder name of its git root. It goes into the path of each repo route:

```bash
curl "http://127.0.0.1:8790/api/r/demo/ready?limit=1"
```

```json
[{"id": "dm-ica", "title": "Add login page", "status": "open", "priority": 1, "issue_type": "feature", "owner": "demo@example.com", "created_at": "2026-12-17T21:57:41Z", "created_by": "Claude", "updated_at": "2026-12-17T21:57:41Z", "dependency_count": 0, "dependent_count": 0, "comment_count": 0}]
```

A write is a POST with a JSON body. It needs the header `X-BD-Lite: 1` and most writes need an `actor`, the name that ends up in the item's history:

```bash
curl -X POST http://127.0.0.1:8790/api/r/demo/comment \
  -H "X-BD-Lite: 1" \
  -H "Content-Type: application/json" \
  -d '{"actor": "deploy-script", "id": "dm-ica", "text": "Deployed to staging"}'
```

```json
{"id": "0c7913b7-24a2-4b86-bbb2-315296a29066", "issue_id": "dm-ica", "author": "deploy-script", "text": "Deployed to staging", "created_at": "2026-12-17T21:58:00Z", "title": "Add login page"}
```

To follow what changes in a repo, poll `GET /api/r/<repo>/events?since=<seq>` and keep the highest `seq` you have seen.

## When a call fails

A failed call returns JSON with the message in `error`. This is the answer to `GET /api/r/demo/ready` on a server with no repo `demo`:

```json
{"error": "not in a bd-lite repo", "exit": 1, "stderr": ["not in a bd-lite repo"], "json": null}
```

| Status | `error` | What to do |
| --- | --- | --- |
| 400 | `bad request: missing field: actor` | A required field is missing from the body. The text after `missing field:` is the field. |
| 401 | `token missing or wrong: set token in config.json to the server token` | The server has a token. Send `Authorization: Bearer <token>`. See [Token](../../guides/several-machines/#token). |
| 403 | `missing X-BD-Lite header` | Add `X-BD-Lite: 1` to the POST. |
| 403 | `host not allowed: <name>` | You reached the server under a name it does not accept. See [Host and Origin checks](../../guides/several-machines/#host-and-origin-checks). |
| 404 | `not in a bd-lite repo` | The repo name is not registered. Check `GET /api/repos`. |
| 404 | `unknown route: /api/nope` | Check the path against the routes below. |
| 409 | `tracker is read-only (a switch is running or writes are off), retry later. With no switch running, run: bd-lite writable on` | Writes are off or a switch is running. Wait for the switch, or turn writes on with `bd-lite writable on`. |

## Stable and internal routes

Each route below is marked stable or internal. The board and the `bd-lite` admin command use the internal routes. Build your own tool on the stable ones.

From 1.0.0 on, stable routes and their documented fields change only in a major version. New routes and fields come in a minor version. Internal routes may change in any release. Releases below 1.0.0 make no such promise.

<!-- generated:start -->
## Requests and authentication

- Base URL: `http://127.0.0.1:8790`.
- Repo name: replace `<repo>` with a URL-encoded registered repo name.
- POST header: send `X-BD-Lite: 1`. Bodies are JSON objects except the import route.
- Token: when configured, send `Authorization: Bearer <token>` or the board cookie `bd_lite_token`. The login link from `bd-lite board start` sets the cookie and keeps its repo selection. With no configured token, token checks pass. A non-loopback bind requires a token. See [Token](../../guides/several-machines/#token) for details.
- Host and Origin: see [Host and Origin checks](../../guides/several-machines/#host-and-origin-checks). For example, set `BD_LITE_ALLOWED_HOSTS=tracker.example.com` to allow that host.

JSON responses use UTF-8. Successful JSON routes return 200. Boolean query values are true only for `1` or `true`. A scalar query uses its last value. Numeric query values must be non-negative integers. A limit of 0 means no limit.

## Shared shapes

- Base issue: `id`, `title`, `description`, `acceptance_criteria`, `design`, `notes`, `status`, `priority`, `issue_type`, `assignee`, `owner`, `external_ref`, `created_at`, `created_by`, `updated_at`, `started_at`, `closed_at`, `close_reason`, `defer_until`. Empty text fields are omitted. Priority is always present. Optional fields are `rank` when ordered, non-empty `labels` array, non-empty `metadata` object and `ephemeral` when true. Unknown imported fields are preserved too.
- List issue: base issue plus `dependency_count`, `dependent_count`, `comment_count`, optional non-empty `dependencies` array of dependency edges and optional `parent`. Dependency counts here count blocks edges only.
- Show issue: base issue plus all-edge `dependency_count`, `dependent_count`, `comment_count`. Optional `dependencies` and requested `dependents` hold brief objects with `id`, `title`, `status`, `priority`, `issue_type`, `created_at`, `updated_at`, `dependency_type`. Those brief timestamps are zero timestamps. `comments_omitted` is true when comments exist. Optional `attachments` entries have `name`, `content_type`, `size`, `created_at`, `created_by`, `url`.
- Dependency edge: `issue_id`, `depends_on_id`, `type`, `created_at`, `created_by`, `metadata`.
- Comment: `id`, `issue_id`, `author`, `text`, `created_at`.
- Export issue: base issue plus `_type` equal to issue, dependency counts as in list, optional non-empty `comments` and `dependencies` arrays. Attachments are not included.
- Event: `seq`, `ts`, `op`, `issue_id`, `issue` as the base snapshot after the change. Non-empty `actor` is included. Optional `dep` has `kind`, `target`, `metadata`. Optional `comment` has `id`, `author`, `text`, `created_at`, `source`. Optional `attachment` holds attachment event data such as `name` for removal. `op` is `create`, `update`, `close`, `comment`, `dep_add`, `dep_remove` or `attachment_remove`. Adding an attachment and writing a memory record no event. Imported event payloads are preserved.
- Rule: `label`, `key`, `values` array, `hint`.

## Errors

Error JSON is `{"error": "message", "exit": 1, "stderr": [], "json": null}`. `error` is the message, `exit` is the bd-compatible process exit code, `stderr` is an array of output lines, and `json` is an optional bd-compatible payload for callers using JSON output. Defaults are exit 1, empty stderr and null json. Compare-and-set mismatches on update can use exit 13.

| Code | When | What to do |
| --- | --- | --- |
| 400 | Bad input or a refused operation. | Read the error and correct the request. For a partial update, check which IDs were saved before retrying. |
| 401 | A missing or wrong token. | Send the configured server token. |
| 403 | Host, Origin or POST header refused. | Check the headers and [Host and Origin settings](../../guides/several-machines/#host-and-origin-checks). |
| 404 | A route, repo, issue or attachment was not found. | Check the path, repo name, issue ID and file name. |
| 409 | The request conflicts with the current state. | Check the write setting, repo mode and any running switch before retrying. |
| 413 | A file is over 10 MB or a request body is over 16 MB. | Send a smaller file or split the request. |
| 415 | A file type is unsupported or does not match its extension. | Use an allowed file type with the matching extension. |
| 500 | An internal error or backup failure. | Check the server logs and the backup folder if a backup failed. |
| 503 | The notifier is closed or too many streams are open. | Reconnect after the server restarts, or close an unused stream. |

A method other than GET or POST gets the plain 501 HTML answer of the Python HTTP server, not error JSON. Repo writes check global read-only state first and return 409. A repo in beads mode also returns 409 with `json` equal to `{"mode": "beads"}`. Admin routes generally work while writes are off, though init-repo requires writes on and replacement routes require writes off. An active tracker switch blocks repos, remove-repo, mode and replace-repo admin writes.

Update can commit some IDs and refuse others. Its partial failure uses status 400 with `error` equal to the first stderr line, `exit`, `stderr` and `json` equal to `{"updated": [{"id": "task-example", "title": "Title"}]}`. The updated IDs have already been committed. A successful update returns only `updated`.

## Routes

### `GET /api/changes`

Stability: **internal**.

Request: Query: `since` defaults to 0, optional `repo`, `include_ephemeral` defaults to false.

Answer: JSON with `seq`, `issues` and `deleted`, the ids deleted after `since`. Each issue uses the list shape plus `repo`. Returns the current snapshot of each changed issue after `since`, ordered by its last event. Ephemeral issues stay out unless requested. `seq` is the greater of the journal maximum and `since`.

### `GET /api/health`

Stability: **stable**.

Request: No query parameters.

Answer: JSON with `ok`, `board`, `board_startup`, `writable`, `schema`, `version`, `home`, `backup`. `backup` is null or the saved backup status with `ok`, `day`, `at`, `error`. Without a valid token when one is configured, answers only `{"ok": true, "auth": "token"}`.

### `GET /api/modes`

Stability: **internal**.

Request: Optional `settled=true` refuses an active tracker or beads switch with 409.

Answer: JSON with `default` and `repos`, such as `{"default": "tracker", "repos": {"repo": "beads"}}`.

### `GET /api/r/<repo>/attachment`

Stability: **stable**.

Request: Query: `id`, `name`.

Answer: The raw file, not JSON. PDF uses attachment disposition, other types use inline. Markdown is served as plain UTF-8 text. Responses set nosniff and a restrictive Content-Security-Policy.

### `GET /api/r/<repo>/blocked`

Stability: **stable**.

Request: Query: optional `parent` for transitive descendants, repeated or comma-separated `label`, `label_any`, `exclude_label`.

Answer: Array of list issues plus `blocked_by_count` and `blocked_by` IDs. Excludes closed and ephemeral issues. Counts blocks targets that are not closed and inherited parent blocking. Ordered by priority, then newest creation time.

### `GET /api/r/<repo>/children`

Stability: **stable**.

Request: Query: `id` of the parent.

Answer: Array of list issues, including closed and ephemeral children.

### `GET /api/r/<repo>/comments`

Stability: **stable**.

Request: Query: `id`.

Answer: Array of comments, ordered by creation time and insertion order.

### `GET /api/r/<repo>/dep-tree`

Stability: **stable**.

Request: Query: required `id`, `direction` down, up or both, default down, `max_depth` default 50 and at least 1.

Answer: Flat array of list issues in depth-first preorder, each visited once, excluding relates-to edges. Each has `depth`, `parent_id` empty for the root, `truncated` false, and `edge_from_parent` except on the root. Shows depths 0 through max_depth minus 1. A missing root gives the same 404 as show.

### `GET /api/r/<repo>/deps`

Stability: **stable**.

Request: Query: repeated or comma-separated `id`, `direction` default `down` or `up`, optional `type`.

Answer: For several IDs with direction down, returns an array of dependency edges. Otherwise returns base issues on the other end with `dependency_type`.

### `GET /api/r/<repo>/events`

Stability: **stable**.

Request: Query: `since` default 0, optional `issue` to filter by issue ID.

Answer: Array of events with `seq` greater than `since`, ordered by sequence. The event journal is never pruned by age. Deleting an issue removes its events. Removing a repo deletes its journal.

### `GET /api/r/<repo>/export`

Stability: **stable**.

Request: Optional `all=true` includes ephemeral issues and memories.

Answer: Plain UTF-8 JSONL. Issue records use the export shape. Memory records have `_type` equal to `memory`, `key`, `value`. No enclosing JSON array.

### `GET /api/r/<repo>/human`

Stability: **stable**.

Request: No query parameters.

Answer: Array of base issues with label `human` that are not closed, or null when none match, to match beads output for an empty queue.

### `GET /api/r/<repo>/list`

Stability: **stable**.

Request: Query: repeated or comma-separated `status`, `label`, `exclude_label`, `label_any`. Optional `type`, `include_ephemeral`, `ephemeral`, `all`, `created_after`, `closed_after`, `title_contains`, `assignee`, `parent`, `external_contains`, repeated `meta=key=value`, and `limit` default 50. Closed issues stay out unless `all` or `status` asks for them. Ephemeral issues stay out unless requested.

Answer: Array of list issues.

### `GET /api/r/<repo>/memories`

Stability: **stable**.

Request: Optional `q` matches key or value without case sensitivity.

Answer: Array of `{"key": "name", "value": "text"}`, ordered by key.

### `GET /api/r/<repo>/query`

Stability: **stable**.

Request: Query: `q` expression, `all` to include closed issues, `limit` default 50. A status in the expression also allows closed issues. Ephemeral issues are excluded.

Answer: Array of list issues.

### `GET /api/r/<repo>/ready`

Stability: **stable**.

Request: Query: repeated or comma-separated `label`, `exclude_label`, and `limit` default 10.

Answer: Array of list issues that are open or have a passed defer date and are not blocked, excluding ephemeral issues. A passed defer date appears as open with no `defer_until`.

### `GET /api/r/<repo>/rules`

Stability: **internal**.

Request: No query parameters.

Answer: Array of rules, ordered by `label` and `key`.

### `GET /api/r/<repo>/search`

Stability: **stable**.

Request: Query: `q`, `limit` default 50. Searches title, description and ID without case sensitivity, including closed issues and excluding ephemeral issues.

Answer: Array of list issues without `dependencies`.

### `GET /api/r/<repo>/show`

Stability: **stable**.

Request: Query: repeated or comma-separated `id`, optional `include_dependents`.

Answer: Array of show issues. Missing IDs cause 404.

### `GET /api/r/<repo>/stale`

Stability: **stable**.

Request: Query: `days` default 30, repeated or comma-separated `status` default open and in_progress, `limit` default 50.

Answer: Array of list issues older than the update cutoff, oldest first, excluding ephemeral issues.

### `GET /api/r/<repo>/stats`

Stability: **stable**.

Request: No query parameters.

Answer: JSON with `schema_version` equal to 1 and `summary` containing `average_lead_time_hours`, `blocked_issues`, `closed_issues`, `deferred_issues`, `epics_eligible_for_closure` equal to 0, `in_progress_issues`, `open_issues`, `pinned_issues`, `ready_issues`, `total_issues`. Ephemeral issues are excluded.

### `GET /api/repos`

Stability: **stable**.

Request: No query parameters.

Answer: Array of `{"name": "repo", "prefix": "task"}`.

### `GET /api/settings`

Stability: **internal**.

Request: No query parameters.

Answer: JSON with `board`, `board_startup`, `writable`, `board_actor`, `beads_repos` as an array of names, journal maximum `seq`, the running `version`, effective boolean `update_check`, and `new_version` as a version string or null.

### `GET /api/stream`

Stability: **internal**.

Request: No query parameters.

Answer: Server-Sent Events, not a JSON response body. Sends `event: change` with JSON `data: {"seq": 1}` on connection and after committed writes. Idle connections get `: ping` after 15 seconds. Notifications may combine writes and the sequence need not change for a settings write. Fetch `/api/changes` to get issue snapshots. At most 8 streams can be open.

### `GET /api/upgrade`

Stability: **internal**.

Request: No query parameters.

Answer: JSON with boolean `running`, the server `version` and `log` containing the last 20 upgrade log lines or an empty string.

### `GET /board`

Stability: **internal**.

Request: Optional `repo` selects a repo in the board UI.

Answer: HTML board page, not JSON. Answers 404 HTML when the board is off and 401 HTML when a token is required.

### `GET /board/login`

Stability: **internal**.

Request: Query: `token`, optional `repo`.

Answer: No JSON. A valid login returns 303 to `/board`, keeping `repo`, and sets the board cookie when a token is configured. A wrong token returns 401 HTML. Board off returns 404 HTML.

### `POST /api/admin/backup`

Stability: **internal**.

Request: JSON: `day` in YYYY-MM-DD form, optional `upload_dir` naming an existing non-symlink staging directory under server home. Makes a consistent database snapshot and JSONL exports.

Answer: JSON with absolute `folder` path. Backup failures return 500.

### `POST /api/admin/board`

Stability: **internal**.

Request: JSON: boolean `board`.

Answer: JSON with boolean `board`.

### `POST /api/admin/board-startup`

Stability: **internal**.

Request: JSON: boolean `startup`. Changes only the startup setting.

Answer: JSON with boolean `board_startup`.

### `POST /api/admin/init-repo`

Stability: **internal**.

Request: JSON: `name`, `prefix`. Requires writes on and refuses an existing repo.

Answer: JSON with `name`, `prefix`.

### `POST /api/admin/mode`

Stability: **internal**.

Request: JSON: optional `repos` mapping names to tracker or beads, optional `default` mode. Unknown repos are refused.

Answer: JSON with `default` and `repos` mapping.

### `POST /api/admin/remove-repo`

Stability: **internal**.

Request: JSON: `name`, optional `force`. A repo with issues needs force. Removes repo data including events, rules and attachments.

Answer: JSON with `name`, `prefix`, `issues_removed`.

### `POST /api/admin/replace-repo`

Stability: **internal**.

Request: JSON: `name`, `prefix`, `issues_jsonl`, `events_jsonl`. Requires writes off. Replaces issues and memories, appends unseen source events and keeps attachments.

Answer: JSON with counts `issues`, `memories`, `events`.

### `POST /api/admin/replace-repos`

Stability: **internal**.

Request: JSON: `repos` array of replacement objects with `name`, `prefix`, `issues_jsonl`, `events_jsonl`, optional `switch_id`. Requires writes off. During a tracker switch the ID and repo set must match. All repos are replaced in one transaction.

Answer: JSON with `repos` mapping repo names to counts `issues`, `memories`, `events`.

### `POST /api/admin/repos`

Stability: **internal**.

Request: JSON: `name`, `prefix`.

Answer: JSON with `name`, `prefix`. Adding the same pair again succeeds.

### `POST /api/admin/rule`

Stability: **internal**.

Request: JSON: `repo`, `label`, `key`, optional `values` array, `hint`, `remove`. An empty values list allows any non-empty value. Create, update and label writes check rules when adding the label or touching the metadata key. Imports and switches do not check rules.

Answer: A rule object, or `label`, `key`, `removed` true when removing.

### `POST /api/admin/settings`

Stability: **internal**.

Request: JSON: `key` must be board_actor, `value` must be non-empty text on one line.

Answer: JSON with `key`, trimmed `value`.

### `POST /api/admin/tracker-switch`

Stability: **internal**.

Request: JSON: non-empty `id`, `action` begin, finish or abort. Begin also needs `repos` mapping names to prefixes, boolean `default` and `resume`. Begins or resumes a write freeze, finishes it or aborts it.

Answer: JSON `{"ok": true}`, also `finished: true` when that switch already finished.

### `POST /api/admin/update-check`

Stability: **internal**.

Request: JSON: boolean `on`. Turns the daily version check on or off.

Answer: JSON with boolean `update_check`.

### `POST /api/admin/upgrade`

Stability: **internal**.

Request: Body ignored. Starts bd-lite upgrade on the server. Refuses an editable install, a running upgrade or an active tracker switch with 409.

Answer: JSON with `started` true and the absolute `log` path.

### `POST /api/admin/writable`

Stability: **internal**.

Request: JSON: `writable`, optional `beads_switch`, `release_beads_switch`, `keep_tracker_switch`. Switch IDs protect the write freeze. Conflicting switches return 409.

Answer: JSON with boolean `writable`.

### `POST /api/r/<repo>/attach`

Stability: **stable**.

Request: JSON: `actor`, `id`, `name`, base64 `data`. Files are limited to 10 MB. Allowed types are PNG, JPEG, GIF, WebP, PDF and UTF-8 Markdown with matching extensions. Names must be base names of 1 to 200 characters without a leading dot or control characters.

Answer: JSON with `id`, `name`, `content_type`, `size`, `created_at`, `created_by`. `size` is the file size. Duplicate names on the same issue are refused.

### `POST /api/r/<repo>/attachment-delete`

Stability: **stable**.

Request: JSON: `actor`, `id`, `name`.

Answer: JSON with `id`, `name`, `removed_at`, `removed_by`.

### `POST /api/r/<repo>/close`

Stability: **stable**.

Request: JSON: `actor`, `ids` array, optional `reason` default Closed, `force` to override another assignee.

Answer: JSON with `closed` array of objects with `id`, `title`, `reason`.

### `POST /api/r/<repo>/comment`

Stability: **stable**.

Request: JSON: `actor`, `id`, non-empty `text`.

Answer: A comment object plus issue `title`.

### `POST /api/r/<repo>/create`

Stability: **stable**.

Request: JSON: required `actor`, `issues` array, optional `owner`. Each issue needs `title`. Optional fields are `description`, `acceptance_criteria`, `design`, `notes`, `priority` default 2, `issue_type` default task, `assignee`, `external_ref`, `ephemeral`, `metadata`, `labels` array, `parent`, `deps` array of type:target strings. An empty dependency type means blocks. Metadata maps non-empty text keys to text values.

Answer: Array of created base issues.

### `POST /api/r/<repo>/defer`

Stability: **stable**.

Request: JSON: `actor`, `ids` array, optional `until` in YYYY-MM-DDTHH:MM:SSZ form. Empty means no wake date. A passed date leaves the issue open.

Answer: JSON with `deferred` array of objects with `id`, `title`.

### `POST /api/r/<repo>/delete`

Stability: **stable**.

Request: JSON: required text `actor`, `ids` array of strings, optional booleans `force`, `cascade`, `dry_run`. Preview unless force is true and dry_run is false. Cascade includes every transitive dependent across all edge types. Read-only mode refuses previews too.

Answer: JSON with boolean `deleted`, `issue_ids`, base `issues`, dependency rows in `dependencies`, connected issues with text references in `references`, `orphaned_issues`, `cascade`, `dry_run`, and counts `dependencies_removed`, `labels_removed`, `events_removed`, `references_updated`. Refused previews include `error`. Missing IDs abort with 404. Permanent deletion also removes comments and attachments, rewrites connected text references and records updates to surviving connected issues in one transaction. It cannot be undone. Restore the nightly backup to get a deleted issue back.

### `POST /api/r/<repo>/dep`

Stability: **stable**.

Request: JSON: `actor`, `op` add or remove, `issue`, `depends_on`, optional `type` default blocks.

Answer: JSON with `issue` and `depends_on` objects containing `id`, `title`, plus `type`.

### `POST /api/r/<repo>/forget`

Stability: **stable**.

Request: JSON: `key`.

Answer: JSON with removed `key`, `value`.

### `POST /api/r/<repo>/human-respond`

Stability: **stable**.

Request: JSON: `actor`, `id`, `text`. Adds a comment prefixed with Response: and closes with reason Responded.

Answer: JSON with `id`.

### `POST /api/r/<repo>/import`

Stability: **stable**.

Request: Raw UTF-8 JSONL body using export records, not a JSON object. Blank lines are ignored. Issues are upserted by `id`, memories by `key`. Unknown issue fields survive export.

Answer: JSON `{"issues": 1, "memories": 0}` with imported record counts.

### `POST /api/r/<repo>/label`

Stability: **stable**.

Request: JSON: `actor`, `op` add or remove, `ids` array, `label`.

Answer: JSON with `ids` array and `label`.

### `POST /api/r/<repo>/remember`

Stability: **stable**.

Request: JSON: non-empty `text`, optional `key`. A missing key is derived from the text.

Answer: JSON with `key`, `value`. Replaces a memory with the same key.

### `POST /api/r/<repo>/reopen`

Stability: **stable**.

Request: JSON: `actor`, `ids` array.

Answer: JSON with `reopened` array of objects with `id`, `title`. Clears close and defer fields.

### `POST /api/r/<repo>/reorder`

Stability: **internal**.

Request: JSON: `actor`, ordered `ids` array, `moved` ID, optional `priority`.

Answer: JSON `{"reordered": 2, "moved": "task-example"}`.

### `POST /api/r/<repo>/undefer`

Stability: **stable**.

Request: JSON: `actor`, `ids` array.

Answer: JSON with `undeferred` array of objects with `id`, `title`.

### `POST /api/r/<repo>/update`

Stability: **stable**.

Request: JSON: required `actor`, `ids` array. Optional `claim`, `if_assignee`, `if_status`, `set`, `add_labels`, `remove_labels`, `set_metadata`, `unset_metadata`, `parent`. `set` accepts `title`, `description`, `acceptance_criteria`, `design`, `notes`, `status`, `priority`, `assignee`, `issue_type`, `external_ref`. Empty `parent` removes the parent. Claim sets assignee to actor and status to in_progress.

Answer: JSON `{"updated": [{"id": "task-example", "title": "Title"}]}`. See [partial failures](#errors).
<!-- generated:end -->

Regenerate this reference with `uv run --locked python scripts/gen_api_docs.py`. [Contribute](../../contribute/) says when.
