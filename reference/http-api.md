# HTTP API

The `bd` client and the board both talk to the server over this API. Use it from a tool that should not start a `bd` process for each call. On one machine you only need a running server.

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

In field names, an item is called `issue`.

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
| 401 | `token missing or wrong: set token in config.json to the server token` | The server has a token. Send `Authorization: Bearer <token>`. See [Token](/bd-lite/guides/several-machines/#token). |
| 403 | `missing X-BD-Lite header` | Add `X-BD-Lite: 1` to the POST. |
| 403 | `host not allowed: <name>` | You reached the server under a name it does not accept. See [Host and Origin checks](/bd-lite/guides/several-machines/#host-and-origin-checks). |
| 404 | `not in a bd-lite repo` | The repo name is not registered. Check `GET /api/repos`. |
| 404 | `unknown route: /api/nope` | Check the path against the routes below. |
| 409 | `tracker is read-only (a switch is running or writes are off), retry later. With no switch running, run: bd-lite writable on` | Writes are off or a switch is running. Wait for the switch, or turn writes on with `bd-lite writable on`. |

## Stable and internal routes

Build your own tool on the stable routes. The board and the `bd-lite` admin command use the internal ones. The samples show only one or two entries of a long answer.

From 1.0.0 on, stable routes and their documented fields change only in a major version. New routes and fields come in a minor version. Internal routes may change in any release. Releases below 1.0.0 make no such promise.

<!-- generated:start -->
## Requests and authentication

- Base URL: `http://127.0.0.1:8790`.
- Repo name: replace `<repo>` with a URL-encoded registered repo name.
- POST header: send `X-BD-Lite: 1`. Bodies are JSON objects except the import route.
- Token: when configured, send `Authorization: Bearer <token>` or the board cookie `bd_lite_token`. The login link from `bd-lite board start` sets the cookie and keeps its repo selection. If you have not configured a token, the server accepts requests without one. The server needs a token to listen on a non-loopback address. See [Token](/bd-lite/guides/several-machines/#token) for details.
- Host and Origin: see [Host and Origin checks](/bd-lite/guides/several-machines/#host-and-origin-checks). For example, set `BD_LITE_ALLOWED_HOSTS=tracker.example.com` to allow that host.

JSON responses use UTF-8. Successful JSON routes return 200. Boolean query values are true only for `1` or `true`. If you repeat a query parameter that takes one value, the server uses the last one. Numeric query values must be non-negative integers. A limit of 0 means no limit.

## Shared shapes

- Base item: `id`, `title`, `description`, `acceptance_criteria`, `design`, `notes`, `status`, `priority`, `issue_type`, `assignee`, `owner`, `external_ref`, `created_at`, `created_by`, `updated_at`, `started_at`, `closed_at`, `close_reason`, `defer_until`. The server leaves out empty text fields. Priority is always present. Optional fields are `rank` when ordered, non-empty `labels` array, non-empty `metadata` object and `ephemeral` when true. The server also keeps unknown imported fields.
- List item: base item plus `dependency_count`, `dependent_count`, `comment_count`, optional non-empty `dependencies` array of dependency edges and optional `parent`. Dependency counts here count blocks edges only. The server adds `attachment_count` only when it is greater than zero.
- Show item: base item plus all-edge `dependency_count`, `dependent_count`, `comment_count`. Optional `dependencies` and requested `dependents` are arrays of brief objects with `id`, `title`, `status`, `priority`, `issue_type`, `created_at`, `updated_at`, `dependency_type`. In these brief objects, `created_at` and `updated_at` are always `0001-01-01T00:00:00Z`. `comments_omitted` is true when comments exist. Optional `attachments` entries have `name`, `content_type`, `size`, `created_at`, `created_by`, `url`.
- Dependency edge: `issue_id`, `depends_on_id`, `type`, `created_at`, `created_by`, `metadata`.
- Comment: `id`, `issue_id`, `author`, `text`, `created_at`.
- Export item: base item plus `_type` equal to `issue`, dependency counts as in list, optional non-empty `comments` and `dependencies` arrays. An export does not include attachments.
- Event: `seq`, `ts`, `op`, `issue_id`, `issue` as the base snapshot after the change. Non-empty `actor` is included. Optional `dep` has `kind`, `target`, `metadata`. Optional `comment` has `id`, `author`, `text`, `created_at`, `source`. Optional `attachment` has the file `name` for an addition or removal. `op` is `create`, `update`, `close`, `comment`, `dep_add`, `dep_remove`, `attachment_add` or `attachment_remove`. Writing a memory records no event. The server keeps imported event payloads as they are.
- Rule: `label`, `key`, `values` array, `hint`.

## Errors

Error JSON is `{"error": "message", "exit": 1, "stderr": [], "json": null}`. `error` is the message, `exit` is the bd-compatible process exit code, `stderr` is an array of output lines, and `json` is an optional bd-compatible payload for callers using JSON output. Defaults are exit 1, empty stderr and null json. An update can return exit 13 when a compare-and-set check does not match.

| Code | When | What to do |
| --- | --- | --- |
| 400 | Bad input or a refused operation. | Read the error and correct the request. For a partial update, check which IDs were saved before retrying. |
| 401 | A missing or wrong token. | Send the configured server token. |
| 403 | Host, Origin or POST header refused. | Check the headers and [Host and Origin settings](/bd-lite/guides/several-machines/#host-and-origin-checks). |
| 404 | A route, repo, item or attachment was not found. | Check the path, repo name, item ID and file name. |
| 409 | The request conflicts with the current state. | Check the write setting, repo mode and any running switch before retrying. |
| 413 | A file is over 10 MB or a request body is over 16 MB. | Send a smaller file or split the request. |
| 415 | A file type is unsupported or does not match its extension. | Use an allowed file type with the matching extension. |
| 500 | An internal error or backup failure. | Check the server logs and the backup folder if a backup failed. |
| 503 | The notifier is closed or too many streams are open. | Reconnect after the server restarts, or close an unused stream. |

A method other than GET or POST gets the plain 501 HTML answer of the Python HTTP server. That answer is not error JSON. Repo writes check global read-only state first and return 409. A repo in beads mode also returns 409 with `json` equal to `{"mode": "beads"}`. Admin routes generally work while writes are off, though init-repo requires writes on and replacement routes require writes off. An active tracker switch blocks repos, remove-repo, rename-repo, mode and replace-repo admin writes.

Update can commit some IDs and refuse others. Its partial failure uses status 400 with `error` equal to the first stderr line, `exit`, `stderr` and `json` equal to `{"updated": [{"id": "task-example", "title": "Title"}]}`. The server has already committed the updated IDs. A successful update returns only `updated`.

## Stable read routes

These routes read data. Build your tool on them.

### `GET /api/health`

Checks that the server is up and which version it runs.

No query parameters.

Answer: JSON with `ok`, `board`, `board_startup`, `writable`, `schema`, `version`, `home`, `backup`. `backup` is null or the saved backup status with `ok`, `day`, `at`, `error`. If the server has a token and you do not send a valid one, it answers only `{"ok": true, "auth": "token"}`.

```text
GET /api/health
```

```json
{
  "ok": true,
  "board": false,
  "board_startup": false,
  "writable": true,
  "schema": 6,
  "version": "1.4.0",
  "home": "/home/demo/.bd-lite/server",
  "backup": null
}
```

### `GET /api/repos`

Lists the repos the server knows.

No query parameters.

Answer: Array of `{"name": "repo", "prefix": "task"}`.

```text
GET /api/repos
```

```json
[
  {
    "name": "demo",
    "prefix": "dm"
  }
]
```

### `GET /api/r/<repo>/list`

Lists items that match your filters.

Query: repeated or comma-separated `status`, `label`, `exclude_label`, `label_any`. Optional `type`, `include_ephemeral`, `ephemeral`, `all`, `created_after`, `closed_after`, `title_contains`, `assignee`, `parent`, `external_contains`, repeated `meta=key=value`, and `limit` default 50. Closed items stay out unless `all` or `status` asks for them. Ephemeral items stay out unless requested.

Answer: Array of list items.

```text
GET /api/r/demo/list?label=web
```

```json
[
  {
    "id": "dm-hkv.1",
    "title": "Add login page",
    "status": "in_progress",
    "priority": 1,
    "issue_type": "feature",
    "assignee": "Claude",
    "owner": "demo@example.com",
    "created_at": "2026-12-24T19:13:59Z",
    "created_by": "Claude",
    "updated_at": "2026-12-24T19:13:59Z",
    "started_at": "2026-12-24T19:13:59Z",
    "labels": [
      "web"
    ],
    "dependencies": [
      {
        "issue_id": "dm-hkv.1",
        "depends_on_id": "dm-hkv",
        "type": "parent-child",
        "created_at": "2026-12-24T19:13:59Z",
        "created_by": "Claude",
        "metadata": "{}"
      }
    ],
    "dependency_count": 0,
    "dependent_count": 1,
    "comment_count": 1,
    "parent": "dm-hkv"
  }
]
```

### `GET /api/r/<repo>/ready`

Finds the work you can start now.

Query: repeated or comma-separated `label`, `exclude_label`, and `limit` default 10.

Answer: Array of list items that you can start: they are not blocked, and they are open or their defer date has passed. Ephemeral items stay out. An item whose defer date has passed shows as open and has no `defer_until`.

```text
GET /api/r/demo/ready?limit=1
```

```json
[
  {
    "id": "dm-old",
    "title": "Tidy the readme",
    "status": "open",
    "priority": 2,
    "issue_type": "task",
    "created_at": "2026-01-05T09:00:00Z",
    "updated_at": "2026-01-05T09:00:00Z",
    "dependency_count": 0,
    "dependent_count": 0,
    "comment_count": 0
  }
]
```

### `GET /api/r/<repo>/show`

Reads items in full.

Query: repeated or comma-separated `id`, optional `include_dependents`.

Answer: Array of show items. Missing IDs cause 404.

```text
GET /api/r/demo/show?id=dm-hkv.1
```

```json
[
  {
    "id": "dm-hkv.1",
    "title": "Add login page",
    "status": "in_progress",
    "priority": 1,
    "issue_type": "feature",
    "assignee": "Claude",
    "owner": "demo@example.com",
    "created_at": "2026-12-24T19:13:59Z",
    "created_by": "Claude",
    "updated_at": "2026-12-24T19:13:59Z",
    "started_at": "2026-12-24T19:13:59Z",
    "labels": [
      "web"
    ],
    "dependencies": [
      {
        "id": "dm-hkv",
        "title": "Sign-in",
        "status": "open",
        "priority": 2,
        "issue_type": "epic",
        "created_at": "0001-01-01T00:00:00Z",
        "updated_at": "0001-01-01T00:00:00Z",
        "dependency_type": "parent-child"
      }
    ],
    "dependent_count": 2,
    "dependency_count": 1,
    "comment_count": 1,
    "comments_omitted": true,
    "attachments": [
      {
        "name": "notes.md",
        "content_type": "text/markdown",
        "size": 36,
        "created_at": "2026-12-24T19:13:59Z",
        "created_by": "Claude",
        "url": "/api/r/demo/attachment?id=dm-hkv.1&name=notes.md"
      }
    ]
  }
]
```

### `GET /api/r/<repo>/search`

Finds items that contain your text.

Query: `q`, repeated `status`, `limit` default 50. Searches title, description, ID, close reason and comment text and ignores case. Ephemeral items stay out. Title, description and ID matches come first. A query of `#` and digits also matches the bare digits. Without `status` it includes each status, closed included.

Answer: Array of list items without `dependencies`.

```text
GET /api/r/demo/search?q=password
```

```json
[
  {
    "id": "dm-hkv.2",
    "title": "Add password reset",
    "status": "open",
    "priority": 2,
    "issue_type": "task",
    "owner": "demo@example.com",
    "created_at": "2026-12-24T19:13:59Z",
    "created_by": "Claude",
    "updated_at": "2026-12-24T19:13:59Z",
    "dependency_count": 1,
    "dependent_count": 0,
    "comment_count": 0,
    "parent": "dm-hkv"
  }
]
```

### `GET /api/r/<repo>/query`

Filters items with a bd query expression.

Query: `q` expression, `all` to include closed items, `limit` default 50. A status in the expression also allows closed items. Ephemeral items stay out.

Answer: Array of list items.

```text
GET /api/r/demo/query?q=priority%3D1
```

```json
[
  {
    "id": "dm-hkv.1",
    "title": "Add login page",
    "status": "in_progress",
    "priority": 1,
    "issue_type": "feature",
    "assignee": "Claude",
    "owner": "demo@example.com",
    "created_at": "2026-12-24T19:13:59Z",
    "created_by": "Claude",
    "updated_at": "2026-12-24T19:13:59Z",
    "started_at": "2026-12-24T19:13:59Z",
    "labels": [
      "web"
    ],
    "dependencies": [
      {
        "issue_id": "dm-hkv.1",
        "depends_on_id": "dm-hkv",
        "type": "parent-child",
        "created_at": "2026-12-24T19:13:59Z",
        "created_by": "Claude",
        "metadata": "{}"
      }
    ],
    "dependency_count": 0,
    "dependent_count": 1,
    "comment_count": 1,
    "parent": "dm-hkv"
  }
]
```

### `GET /api/r/<repo>/children`

Lists the items under a parent.

Query: `id` of the parent.

Answer: Array of list items, including closed and ephemeral children.

```text
GET /api/r/demo/children?id=dm-hkv&limit=1
```

```json
[
  {
    "id": "dm-hkv.1",
    "title": "Add login page",
    "status": "in_progress",
    "priority": 1,
    "issue_type": "feature",
    "assignee": "Claude",
    "owner": "demo@example.com",
    "created_at": "2026-12-24T19:13:59Z",
    "created_by": "Claude",
    "updated_at": "2026-12-24T19:13:59Z",
    "started_at": "2026-12-24T19:13:59Z",
    "labels": [
      "web"
    ],
    "dependencies": [
      {
        "issue_id": "dm-hkv.1",
        "depends_on_id": "dm-hkv",
        "type": "parent-child",
        "created_at": "2026-12-24T19:13:59Z",
        "created_by": "Claude",
        "metadata": "{}"
      }
    ],
    "dependency_count": 0,
    "dependent_count": 1,
    "comment_count": 1,
    "parent": "dm-hkv"
  }
]
```

### `GET /api/r/<repo>/comments`

Reads the comments on an item.

Query: `id`.

Answer: Array of comments, ordered by creation time and insertion order.

```text
GET /api/r/demo/comments?id=dm-hkv.1
```

```json
[
  {
    "id": "3fc4a6c2-6e30-4e19-95ed-da519d041941",
    "issue_id": "dm-hkv.1",
    "author": "Claude",
    "text": "Form is done, tests next",
    "created_at": "2026-12-24T19:13:59Z"
  }
]
```

### `GET /api/r/<repo>/deps`

Lists what an item depends on, or what depends on it.

Query: repeated or comma-separated `id`, `direction` default `down` or `up`, optional `type`.

Answer: For several IDs with direction down, returns an array of dependency edges. Otherwise returns base items on the other end with `dependency_type`.

```text
GET /api/r/demo/deps?id=dm-hkv.2&type=blocks
```

```json
[
  {
    "id": "dm-hkv.1",
    "title": "Add login page",
    "status": "in_progress",
    "priority": 1,
    "issue_type": "feature",
    "assignee": "Claude",
    "owner": "demo@example.com",
    "created_at": "2026-12-24T19:13:59Z",
    "created_by": "Claude",
    "updated_at": "2026-12-24T19:13:59Z",
    "started_at": "2026-12-24T19:13:59Z",
    "labels": [
      "web"
    ],
    "dependency_type": "blocks"
  }
]
```

### `GET /api/r/<repo>/dep-tree`

Shows the whole chain of dependencies around one item.

Query: required `id`, `direction` down, up or both, default down, `max_depth` default 50 and at least 1.

Answer: Flat array of list items in depth-first preorder. Each item appears once. The tree does not follow relates-to edges. Each has `depth`, `parent_id` empty for the root, `truncated` false, and `edge_from_parent` except on the root. Shows depths 0 through max_depth minus 1. A missing root gives the same 404 as show.

```text
GET /api/r/demo/dep-tree?id=dm-hkv.2&max_depth=2&direction=down
```

```json
[
  {
    "id": "dm-hkv.2",
    "title": "Add password reset",
    "status": "open",
    "priority": 2,
    "issue_type": "task",
    "owner": "demo@example.com",
    "created_at": "2026-12-24T19:13:59Z",
    "created_by": "Claude",
    "updated_at": "2026-12-24T19:13:59Z",
    "dependencies": [
      {
        "issue_id": "dm-hkv.2",
        "depends_on_id": "dm-hkv",
        "type": "parent-child",
        "created_at": "2026-12-24T19:13:59Z",
        "created_by": "Claude",
        "metadata": "{}"
      },
      {
        "issue_id": "dm-hkv.2",
        "depends_on_id": "dm-hkv.1",
        "type": "blocks",
        "created_at": "2026-12-24T19:13:59Z",
        "created_by": "Claude",
        "metadata": "{}"
      }
    ],
    "dependency_count": 1,
    "dependent_count": 0,
    "comment_count": 0,
    "parent": "dm-hkv",
    "depth": 0,
    "parent_id": "",
    "truncated": false
  },
  {
    "id": "dm-hkv",
    "title": "Sign-in",
    "status": "open",
    "priority": 2,
    "issue_type": "epic",
    "owner": "demo@example.com",
    "created_at": "2026-12-24T19:13:59Z",
    "created_by": "Claude",
    "updated_at": "2026-12-24T19:13:59Z",
    "dependency_count": 0,
    "dependent_count": 0,
    "comment_count": 0,
    "depth": 1,
    "parent_id": "dm-hkv.2",
    "truncated": false,
    "edge_from_parent": "parent-child"
  }
]
```

### `GET /api/r/<repo>/blocked`

Lists work that waits on other work.

Query: optional `parent`, `unlisted=true`, repeated or comma-separated `label`, `label_any`, `exclude_label`. With `parent`, you get only the items below that parent, at any depth.

Answer: Array of list items plus `blocked_by_count` and `blocked_by` IDs. Excludes closed and ephemeral items. The count covers `blocks` targets that are not closed. If the item only waits because its parent is blocked, the count is 1 and `blocked_by` has the parent ID. Ordered by priority, then newest creation time. With `unlisted=true`, you get the list items that have status `blocked` and are not blocked by a dependency. The filters and order stay the same, and you get no `blocked_by_count` or `blocked_by`.

```text
GET /api/r/demo/blocked
```

```json
[
  {
    "id": "dm-hkv.2",
    "title": "Add password reset",
    "status": "open",
    "priority": 2,
    "issue_type": "task",
    "owner": "demo@example.com",
    "created_at": "2026-12-24T19:13:59Z",
    "created_by": "Claude",
    "updated_at": "2026-12-24T19:13:59Z",
    "dependencies": [
      {
        "issue_id": "dm-hkv.2",
        "depends_on_id": "dm-hkv",
        "type": "parent-child",
        "created_at": "2026-12-24T19:13:59Z",
        "created_by": "Claude",
        "metadata": "{}"
      },
      {
        "issue_id": "dm-hkv.2",
        "depends_on_id": "dm-hkv.1",
        "type": "blocks",
        "created_at": "2026-12-24T19:13:59Z",
        "created_by": "Claude",
        "metadata": "{}"
      }
    ],
    "dependency_count": 1,
    "dependent_count": 0,
    "comment_count": 0,
    "parent": "dm-hkv",
    "blocked_by_count": 1,
    "blocked_by": [
      "dm-hkv.1"
    ]
  }
]
```

### `GET /api/r/<repo>/human`

Lists the items that wait on a person.

No query parameters.

Answer: Array of base items with label `human` that are not closed, or null when none match, to match beads output for an empty queue.

```text
GET /api/r/demo/human
```

```json
[
  {
    "id": "dm-uvr",
    "title": "Pick a mail provider",
    "status": "open",
    "priority": 2,
    "issue_type": "task",
    "owner": "demo@example.com",
    "created_at": "2026-12-24T19:13:59Z",
    "created_by": "Claude",
    "updated_at": "2026-12-24T19:13:59Z",
    "labels": [
      "human"
    ]
  }
]
```

### `GET /api/r/<repo>/stale`

Finds items nobody has touched for a while.

Query: `days` default 30, repeated or comma-separated `status` default open and in_progress, `limit` default 50.

Answer: Array of list items last updated more than `days` days ago, oldest first. Ephemeral items stay out.

```text
GET /api/r/demo/stale?limit=1
```

```json
[
  {
    "id": "dm-old",
    "title": "Tidy the readme",
    "status": "open",
    "priority": 2,
    "issue_type": "task",
    "created_at": "2026-01-05T09:00:00Z",
    "updated_at": "2026-01-05T09:00:00Z",
    "dependency_count": 0,
    "dependent_count": 0,
    "comment_count": 0
  }
]
```

### `GET /api/r/<repo>/stats`

Counts items by state.

No query parameters.

Answer: JSON with `schema_version` equal to 1 and `summary` containing `average_lead_time_hours`, `blocked_issues`, `closed_issues`, `deferred_issues`, `epics_eligible_for_closure` equal to 0, `in_progress_issues`, `open_issues`, `pinned_issues`, `ready_issues`, `status_blocked_issues`, `total_issues`. `blocked_issues` counts items blocked by a dependency. `status_blocked_issues` counts items with status `blocked`. The counts leave out ephemeral items.

```text
GET /api/r/demo/stats
```

```json
{
  "schema_version": 1,
  "summary": {
    "average_lead_time_hours": 0,
    "blocked_issues": 1,
    "closed_issues": 0,
    "deferred_issues": 1,
    "epics_eligible_for_closure": 0,
    "in_progress_issues": 1,
    "open_issues": 5,
    "pinned_issues": 0,
    "ready_issues": 4,
    "status_blocked_issues": 0,
    "total_issues": 7
  }
}
```

### `GET /api/r/<repo>/memories`

Reads the saved notes of a repo.

Query: optional `q` matches key or value and ignores case.

Answer: Array of `{"key": "name", "value": "text"}`, ordered by key.

```text
GET /api/r/demo/memories
```

```json
[
  {
    "key": "test-command",
    "value": "Run tests with make test"
  }
]
```

### `GET /api/r/<repo>/events`

Reads the history of changes so you can follow what happens in a repo.

Query: `since` default 0, optional `issue` to filter by item ID.

Answer: Array of events with `seq` greater than `since`, ordered by sequence. The server keeps events, however old they are. Deleting an item removes its events. Removing a repo deletes its journal.

```text
GET /api/r/demo/events?since=0&issue=dm-j06
```

```json
[
  {
    "seq": 9,
    "ts": "2026-12-24T19:13:59Z",
    "op": "create",
    "issue_id": "dm-j06",
    "actor": "Claude",
    "issue": {
      "id": "dm-j06",
      "title": "Try another font",
      "status": "open",
      "priority": 2,
      "issue_type": "task",
      "owner": "demo@example.com",
      "created_at": "2026-12-24T19:13:59Z",
      "created_by": "Claude",
      "updated_at": "2026-12-24T19:13:59Z"
    }
  }
]
```

### `GET /api/r/<repo>/attachment`

Downloads one attached file.

Query: `id`, `name`.

Answer: The raw file. PDF uses attachment disposition and other types use inline. The server sends Markdown as plain UTF-8 text. Responses set nosniff and a restrictive Content-Security-Policy.

```text
GET /api/r/demo/attachment?id=dm-hkv.1&name=notes.md
```

```text
# Login notes

Use the shared form.
```

### `GET /api/r/<repo>/export`

Dumps a whole repo as JSONL so you can keep a copy or move it.

Query: optional `all=true` includes ephemeral items and memories.

Answer: Plain UTF-8 JSONL. Item records use the export shape. Memory records have `_type` equal to `memory`, `key`, `value`. Each record is on its own line, and the file has no JSON array around the records.

```text
GET /api/r/demo/export?all=true
```

```text
{"_type":"issue","id":"dm-hkv.1","title":"Add login page","status":"in_progress","priority":1,"issue_type":"feature","assignee":"Claude","owner":"demo@example.com","created_at":"2026-12-24T19:13:59Z","created_by":"Claude","updated_at":"2026-12-24T19:13:59Z","started_at":"2026-12-24T19:13:59Z","labels":["web"],"comments":[{"id":"3fc4a6c2-6e30-4e19-95ed-da519d041941","issue_id":"dm-hkv.1","author":"Claude","text":"Form is done, tests next","created_at":"2026-12-24T19:13:59Z"}],"dependencies":[{"issue_id":"dm-hkv.1","depends_on_id":"dm-hkv","type":"parent-child","created_at":"2026-12-24T19:13:59Z","created_by":"Claude","metadata":"{}"}],"dependency_count":0,"dependent_count":1,"comment_count":1}
{"_type":"memory","key":"test-command","value":"Run tests with make test"}
```

## Stable write routes

These routes change data. Build your tool on them.

### `POST /api/r/<repo>/create`

Creates new items.

JSON: required `actor`, `issues` array, optional `owner`. Each item needs `title`. Optional fields are `description`, `acceptance_criteria`, `design`, `notes`, `priority` default 2, `issue_type` default task, `assignee`, `external_ref`, `ephemeral`, `metadata`, `labels` array, `parent`, `deps` array of type:target strings. An empty dependency type means blocks. Metadata maps non-empty text keys to text values.

Answer: Array of created base items.

```text
POST /api/r/demo/create
{"actor": "Claude", "owner": "demo@example.com", "issues": [{"title": "Add login page", "issue_type": "feature", "priority": 1, "parent": "dm-hkv", "labels": ["web"]}]}
```

```json
[
  {
    "id": "dm-hkv.1",
    "title": "Add login page",
    "status": "open",
    "priority": 1,
    "issue_type": "feature",
    "owner": "demo@example.com",
    "created_at": "2026-12-24T19:13:59Z",
    "created_by": "Claude",
    "updated_at": "2026-12-24T19:13:59Z",
    "labels": [
      "web"
    ]
  }
]
```

### `POST /api/r/<repo>/update`

Changes fields, labels, metadata or the parent, and claims work.

JSON: required `actor`, `ids` array. Optional `claim`, `if_assignee`, `if_status`, `set`, `add_labels`, `remove_labels`, `set_metadata`, `unset_metadata`, `parent`. `set` accepts `title`, `description`, `acceptance_criteria`, `design`, `notes`, `status`, `priority`, `assignee`, `issue_type`, `external_ref`. Empty `parent` removes the parent. Claim sets assignee to actor and status to in_progress.

Answer: JSON `{"updated": [{"id": "task-example", "title": "Title"}]}`. See [partial failures](#errors).

```text
POST /api/r/demo/update
{"actor": "Claude", "ids": ["dm-hkv.1"], "claim": true}
```

```json
{
  "updated": [
    {
      "id": "dm-hkv.1",
      "title": "Add login page"
    }
  ]
}
```

### `POST /api/r/<repo>/close`

Closes finished items.

JSON: `actor`, `ids` array, optional `reason` default Closed, `force` to override another assignee.

Answer: JSON with `closed` array of objects with `id`, `title`, `reason`.

```text
POST /api/r/demo/close
{"actor": "Claude", "ids": ["dm-hkv.1"], "reason": "Login page is live"}
```

```json
{
  "closed": [
    {
      "id": "dm-hkv.1",
      "title": "Add login page",
      "reason": "Login page is live"
    }
  ]
}
```

### `POST /api/r/<repo>/reopen`

Opens closed items again.

JSON: `actor`, `ids` array.

Answer: JSON with `reopened` array of objects with `id`, `title`. Clears close and defer fields.

```text
POST /api/r/demo/reopen
{"actor": "Claude", "ids": ["dm-hkv.1"]}
```

```json
{
  "reopened": [
    {
      "id": "dm-hkv.1",
      "title": "Add login page"
    }
  ]
}
```

### `POST /api/r/<repo>/defer`

Puts items aside until later.

JSON: `actor`, `ids` array, optional `until` in YYYY-MM-DDTHH:MM:SSZ form. Empty means no wake date. A passed date leaves the item open.

Answer: JSON with `deferred` array of objects with `id`, `title`.

```text
POST /api/r/demo/defer
{"actor": "Claude", "ids": ["dm-bsn"], "until": "2030-01-01T09:00:00Z"}
```

```json
{
  "deferred": [
    {
      "id": "dm-bsn",
      "title": "Add dark theme"
    }
  ]
}
```

### `POST /api/r/<repo>/undefer`

Brings deferred items back.

JSON: `actor`, `ids` array.

Answer: JSON with `undeferred` array of objects with `id`, `title`.

```text
POST /api/r/demo/undefer
{"actor": "Claude", "ids": ["dm-bsn"]}
```

```json
{
  "undeferred": [
    {
      "id": "dm-bsn",
      "title": "Add dark theme"
    }
  ]
}
```

### `POST /api/r/<repo>/dep`

Adds or removes a link between two items.

JSON: `actor`, `op` add or remove, `issue`, `depends_on`, optional `type` default blocks.

Answer: JSON with `issue` and `depends_on` objects containing `id`, `title`, plus `type`.

```text
POST /api/r/demo/dep
{"actor": "Claude", "op": "add", "issue": "dm-bsn", "depends_on": "dm-hkv.1", "type": "related"}
```

```json
{
  "issue": {
    "id": "dm-bsn",
    "title": "Add dark theme"
  },
  "depends_on": {
    "id": "dm-hkv.1",
    "title": "Add login page"
  },
  "type": "related"
}
```

### `POST /api/r/<repo>/label`

Adds or removes a label on several items.

JSON: `actor`, `op` add or remove, `ids` array, `label`.

Answer: JSON with `ids` array and `label`.

```text
POST /api/r/demo/label
{"actor": "Claude", "op": "add", "ids": ["dm-bsn", "dm-j06"], "label": "idea"}
```

```json
{
  "ids": [
    "dm-bsn",
    "dm-j06"
  ],
  "label": "idea"
}
```

### `POST /api/r/<repo>/comment`

Adds a comment to an item.

JSON: `actor`, `id`, non-empty `text`.

Answer: A comment object plus item `title`.

```text
POST /api/r/demo/comment
{"actor": "Claude", "id": "dm-hkv.1", "text": "Form is done, tests next"}
```

```json
{
  "id": "3fc4a6c2-6e30-4e19-95ed-da519d041941",
  "issue_id": "dm-hkv.1",
  "author": "Claude",
  "text": "Form is done, tests next",
  "created_at": "2026-12-24T19:13:59Z",
  "title": "Add login page"
}
```

### `POST /api/r/<repo>/human-respond`

Answers an item that waits on a person and closes it.

JSON: `actor`, `id`, `text`. Adds a comment prefixed with Response: and closes with reason Responded.

Answer: JSON with `id`.

```text
POST /api/r/demo/human-respond
{"actor": "Sam", "id": "dm-uvr", "text": "Use the provider we have"}
```

```json
{
  "id": "dm-uvr"
}
```

### `POST /api/r/<repo>/attach`

Attaches a file to an item.

JSON: `actor`, `id`, `name`, base64 `data`. A file can be up to 10 MB. Allowed types are PNG, JPEG, GIF, WebP, PDF and UTF-8 Markdown with matching extensions. Names must be base names of 1 to 200 characters without a leading dot or control characters.

Answer: JSON with `id`, `name`, `content_type`, `size`, `created_at`, `created_by`. `size` is the file size. The server refuses a second file with the same name on the same item.

```text
POST /api/r/demo/attach
{"actor": "Claude", "id": "dm-hkv.1", "name": "notes.md", "data": "IyBMb2dpbiBub3RlcwoKVXNlIHRoZSBzaGFyZWQgZm9ybS4K"}
```

```json
{
  "id": "dm-hkv.1",
  "name": "notes.md",
  "content_type": "text/markdown",
  "size": 36,
  "created_at": "2026-12-24T19:13:59Z",
  "created_by": "Claude"
}
```

### `POST /api/r/<repo>/attachment-delete`

Removes an attached file.

JSON: `actor`, `id`, `name`.

Answer: JSON with `id`, `name`, `removed_at`, `removed_by`.

```text
POST /api/r/demo/attachment-delete
{"actor": "Claude", "id": "dm-hkv.1", "name": "notes.md"}
```

```json
{
  "id": "dm-hkv.1",
  "name": "notes.md",
  "removed_at": "2026-12-24T19:13:59Z",
  "removed_by": "Claude"
}
```

### `POST /api/r/<repo>/remember`

Saves a note for the repo.

JSON: non-empty `text`, optional `key`. If you send no key, the server makes one from the text.

Answer: JSON with `key`, `value`. Replaces a memory with the same key.

```text
POST /api/r/demo/remember
{"key": "test-command", "text": "Run tests with make test"}
```

```json
{
  "key": "test-command",
  "value": "Run tests with make test"
}
```

### `POST /api/r/<repo>/forget`

Removes a saved note.

JSON: `key`.

Answer: JSON with removed `key`, `value`.

```text
POST /api/r/demo/forget
{"key": "test-command"}
```

```json
{
  "key": "test-command",
  "value": "Run tests with make test"
}
```

### `POST /api/r/<repo>/import`

Loads items and notes from JSONL.

The body is raw UTF-8 JSONL made of export records. This route does not take a JSON object. The server ignores blank lines. It matches items by `id` and memories by `key`, updates a match and adds the rest. A later export still has the unknown item fields.

Answer: JSON `{"issues": 1, "memories": 0}` with imported record counts.

```text
POST /api/r/demo/import
{"id": "dm-imp", "title": "Imported item", "status": "open"}
```

```json
{
  "issues": 1,
  "memories": 0
}
```

### `POST /api/r/<repo>/delete`

Removes items for good, or previews what that would remove.

JSON: required text `actor`, `ids` array of strings, optional booleans `force`, `cascade`, `dry_run`. You get a preview unless `force` is true and `dry_run` is false. With `cascade`, the delete also removes each item that depends on the ones in `ids`, directly or through other items, across all edge types. Read-only mode refuses previews too.

Answer: JSON with boolean `deleted`, `issue_ids`, base `issues`, dependency rows in `dependencies`, connected items with text references in `references`, `orphaned_issues`, `cascade`, `dry_run`, and counts `dependencies_removed`, `labels_removed`, `events_removed`, `references_updated`. Refused previews include `error`. Missing IDs abort with 404. Permanent deletion also removes comments and attachments. It rewrites text references in the connected items that stay, and records those updates. All of this happens in one transaction. You cannot undo it. Restore the nightly backup to get a deleted item back.

```text
POST /api/r/demo/delete
{"actor": "Claude", "ids": ["dm-j06"], "force": true}
```

```json
{
  "deleted": true,
  "issue_ids": [
    "dm-j06"
  ],
  "issues": [
    {
      "id": "dm-j06",
      "title": "Try another font",
      "status": "open",
      "priority": 2,
      "issue_type": "task",
      "owner": "demo@example.com",
      "created_at": "2026-12-24T19:13:59Z",
      "created_by": "Claude",
      "updated_at": "2026-12-24T19:13:59Z",
      "labels": [
        "idea"
      ]
    }
  ],
  "dependencies": [],
  "references": [],
  "orphaned_issues": [],
  "dependencies_removed": 0,
  "labels_removed": 1,
  "events_removed": 2,
  "references_updated": 0,
  "cascade": false,
  "dry_run": false
}
```

## Internal routes

The board and the `bd-lite` admin command use these routes. They may change in any release.

### `GET /api/r/<repo>/rules`

Reads the metadata rules of a repo.

No query parameters.

Answer: Array of rules, ordered by `label` and `key`.

### `POST /api/r/<repo>/reorder`

Saves the order of cards dragged on the board.

JSON: `actor`, ordered `ids` array, `moved` ID, optional `priority`.

Answer: JSON `{"reordered": 2, "moved": "task-example"}`.

### `GET /api/r/<repo>/closed-search`

Searches all closed items for the board.

Query: `q` matches ID, title and description, optional `label` matches part of a label, `type` and `priority` are exact filters, `limit` defaults to 20. `q` and `label` ignore case and surrounding spaces. Ephemeral items stay out.

Answer: JSON with `items` in list shape, including dependencies, and `total`, which counts all matches before the limit applies. The newest closed items come first, and items closed at the same time sort by ID.

### `GET /api/upgrade`

Reports how a running upgrade is doing.

No query parameters.

Answer: JSON with boolean `running`, the server `version` and `log` containing the last 20 upgrade log lines or an empty string.

### `GET /api/changes`

Gives the board the items that changed since it last looked.

Query: `since` defaults to 0, optional `repo`, `include_ephemeral` defaults to false.

Answer: JSON with `seq`, `issues` and `deleted`, the ids deleted after `since`. Each item uses the list shape plus `repo`. Returns the current snapshot of each changed item after `since`, ordered by its last event. Ephemeral items stay out unless requested. `seq` is the highest `seq` in the journal, or `since` when that is higher.

### `GET /board`

Serves the board page.

Query: optional `repo` selects a repo in the board UI.

Answer: The HTML board page. Answers 404 HTML when the board is off and 401 HTML when a token is required.

### `GET /api/settings`

Reads the server settings the board shows.

No query parameters.

Answer: JSON with `board`, `board_startup`, `writable`, `board_actor`, `beads_repos` as an array of names, the highest `seq` in the journal, the running `version`, effective boolean `update_check`, and `new_version` as a version string or null.

### `GET /api/modes`

Tells whether each repo runs on bd-lite or beads.

Optional `settled=true` refuses an active tracker or beads switch with 409.

Answer: JSON with `default` and `repos`, such as `{"default": "tracker", "repos": {"repo": "beads"}}`.

### `GET /api/stream`

Tells the board the moment something changes.

No query parameters.

Answer: A stream of Server-Sent Events. Sends `event: change` with JSON `data: {"seq": 1}` on connection and after committed writes. Idle connections get `: ping` after 15 seconds. One notification can cover several writes. A settings write can send one with the same `seq` as before. Fetch `/api/changes` to get item snapshots. At most 8 streams can be open.

### `POST /api/admin/repos`

Registers a repo.

JSON: `name`, `prefix`.

Answer: JSON with `name`, `prefix`. Adding the same pair again succeeds.

### `POST /api/admin/init-repo`

Registers a new repo for `bd init`.

JSON: `name`, `prefix`. Requires writes on and refuses an existing repo.

Answer: JSON with `name`, `prefix`.

### `POST /api/admin/remove-repo`

Removes a repo and its data.

JSON: `name`, optional `force`. A repo with items needs force. Removes repo data including events, rules and attachments.

Answer: JSON with `name`, `prefix`, `issues_removed`.

### `POST /api/admin/rename-repo`

Renames a repo.

JSON: `old`, `new`. Keeps the prefix and all repo data. Refuses an unknown old name and a taken new name.

Answer: JSON with the new `name` and `prefix`.

### `POST /api/admin/writable`

Turns writes on or off.

JSON: `writable`, optional `beads_switch`, `release_beads_switch`, `keep_tracker_switch`. While a switch keeps writes off, a request from another switch gets 409. The switch ID tells them apart.

Answer: JSON with boolean `writable`.

### `POST /api/admin/mode`

Sets which repos run on bd-lite or beads.

JSON: optional `repos` mapping names to tracker or beads, optional `default` mode. The server refuses unknown repos.

Answer: JSON with `default` and `repos` mapping.

### `POST /api/admin/settings`

Sets the name the board writes under.

JSON: `key` must be board_actor, `value` must be non-empty text on one line.

Answer: JSON with `key`, trimmed `value`.

### `POST /api/admin/rule`

Sets or removes a metadata rule.

JSON: `repo`, `label`, `key`, optional `values` array, `hint`, `remove`. An empty values list allows any non-empty value. Create, update and label writes check rules when adding the label or touching the metadata key. Imports and switches do not check rules.

Answer: A rule object, or `label`, `key`, `removed` true when removing.

### `POST /api/admin/replace-repo`

Replaces one repo's data during a switch.

JSON: `name`, `prefix`, `issues_jsonl`, `events_jsonl`. Requires writes off. Replaces items and memories, appends unseen source events and keeps attachments.

Answer: JSON with counts `issues`, `memories`, `events`.

### `POST /api/admin/replace-repos`

Replaces several repos in one go during a switch.

JSON: `repos` array of replacement objects with `name`, `prefix`, `issues_jsonl`, `events_jsonl`, optional `switch_id`. Requires writes off. During a tracker switch the ID and repo set must match. The server replaces all repos in one transaction.

Answer: JSON with `repos` mapping repo names to counts `issues`, `memories`, `events`.

### `POST /api/admin/tracker-switch`

Keeps writes off while repos move to bd-lite.

JSON: non-empty `id`, `action` begin, finish or abort. Begin also needs `repos` mapping names to prefixes, boolean `default` and `resume`. `begin` starts a write freeze, or resumes one when `resume` is true. `finish` and `abort` end it.

Answer: JSON `{"ok": true}`, also `finished: true` when that switch already finished.

### `POST /api/admin/board-startup`

Sets whether the server serves the board after a restart.

JSON: boolean `startup`. Changes only the startup setting.

Answer: JSON with boolean `board_startup`.

### `POST /api/admin/board`

Turns the board on or off.

JSON: boolean `board`.

Answer: JSON with boolean `board`.

### `POST /api/admin/update-check`

Turns the daily version check on or off.

JSON: boolean `on`.

Answer: JSON with boolean `update_check`.

### `POST /api/admin/upgrade`

Upgrades the server from the board.

The server ignores the body. Starts bd-lite upgrade on the server. Refuses an editable install, a running upgrade or an active tracker switch with 409.

Answer: JSON with `started` true and the absolute `log` path.

### `GET /board/login`

Signs a browser in to the board from a link.

Query: `token`, optional `repo`.

Answer: A valid login returns 303 to `/board`, keeping `repo`, and sets the board cookie when a token is configured. A wrong token returns 401 HTML. When the board is off, it returns 404 HTML.

### `POST /api/admin/backup`

Writes a backup on the server's disk.

JSON: `day` in YYYY-MM-DD form, optional `upload_dir` naming an existing non-symlink staging directory under server home. Makes a consistent database snapshot and JSONL exports.

Answer: JSON with absolute `folder` path. Backup failures return 500.
<!-- generated:end -->