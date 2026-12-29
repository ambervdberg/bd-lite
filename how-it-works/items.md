# Items

An item is one piece of work in a repo, such as a task or a bug. It has an id like `demo-shop-sza` and a title. It can also have a description, acceptance criteria, design text, notes, an assignee and comments.

`bd create` makes an item, `bd update` changes it and `bd show <id>` prints it. `bd <command> --help` lists the flags of each command.

## Types

The type says what kind of work an item is: `task`, `bug`, `feature`, `chore`, `epic` or `signal`. A new item is a `task` unless you pass `--type`.

`epic` is for a large piece of work that you split into [child items](#parents-and-children). For `signal`, see [Ephemeral items and signals](#ephemeral-items-and-signals).

## Statuses

| Status | Meaning | How an item gets there |
| --- | --- | --- |
| `open` | Not started | A new item starts here. `bd reopen <id>` brings a closed one back. |
| `in_progress` | Someone is working on it | `bd update <id> --claim` sets it and makes you the assignee. |
| `blocked` | Stuck on something that is not another item | `bd update <id> --status blocked` |
| `deferred` | Put aside | `bd defer <id>`, with `--until <date>` to bring it back on that date |
| `closed` | Done or dropped | `bd close <id> --reason "..."` |

`bd ready` lists the `open` items that have no open [blocker](#dependencies). If an item is assigned to someone else, `bd close` refuses unless you pass `--force`.

## Priority

Priority runs from 0 to 4, and 0 is the most urgent. A new item gets 2. Set it with `--priority 1` or `-p P1`. `bd ready` lists the most urgent items first.

## Labels

A label is any word you put on an item, so you can group and filter items.

```console
$ bd create "Cart total" --labels shop,frontend --silent
demo-shop-fm5
$ bd label add demo-shop-fm5 urgent
$ bd list --label shop
```

`bd label remove <id> <label>` takes one off and `bd label list-all` counts them.

## Parents and children

`--parent <id>` on `bd create` or `bd update` puts an item under another one. `bd update <id> --parent ""` takes it out again. An item has one parent.

```console
$ bd create "Checkout page" --type epic --silent
demo-shop-n2y
$ bd create "Coupon field" --parent demo-shop-n2y --silent
demo-shop-n2y.1
```

A child made with `bd create --parent` gets the parent's id plus a number, and copies the parent's labels. While the parent is blocked, its children are blocked too.

## Dependencies

A dependency, or dep, links one item to another. `bd dep add <item> <other>` makes the first item wait until the other is closed. The type of the dep says what the link means:

| Type | Meaning | Blocks |
| --- | --- | --- |
| `blocks` | The item waits for the other one. This is the default. | Until the other item is closed |
| `parent-child` | The item is a child of the other one. `--parent` makes this dep. | While the parent is blocked |
| `discovered-from` | Someone found the item while working on the other one. | No |

Pick a type with `bd dep add --type <type>`, or on create with `--deps <type>:<id>`. An id alone means `blocks`. bd-lite also stores other type names, and they block nothing.

- Adding a dep does not change the item's status. `bd blocked` lists the items that wait on a dep. `bd list --status blocked` lists the items with status `blocked`.
- A dep can point at an item in another repo.
- bd-lite refuses a `blocks` or `parent-child` dep that would make a loop.
- `bd dep list <id>` lists the deps, `bd dep tree <id>` draws them and `bd dep remove <item> <other>` removes one.

## The human label

An item with the `human` label waits for a person. `bd human list` shows the open ones. [Questions for you](/bd-lite/how-it-works/agents/#questions-for-you) shows how an agent asks and how you answer.

## Ephemeral items and signals

An ephemeral item is a short lived note that stays out of your work lists. Make one with `bd create --ephemeral`. Its id has `wisp` in it, such as `demo-shop-wisp-zkg`.

Ephemeral items do not show in `bd list`, `bd ready`, `bd blocked`, `bd search` or on the board. `bd list --ephemeral` shows only them and `bd list --include-ephemeral` shows them with the rest. `bd show <id>` prints one as usual.

A signal is an item of type `signal` that records something about the work itself, such as a problem an agent ran into. Make it ephemeral to keep it out of the work lists.

## Metadata

An item can have text keys with text values, for facts that do not fit a label.

- `bd create "Title" --meta key=value` sets a key. Repeat `--meta` for more keys. `--meta-file <file>` reads a JSON object, and a `--meta` on the command line wins over the file.
- `bd update <id> --meta key=value` sets a key and `--unset-meta key` removes one.
- `bd list --meta key=value` filters. If you pass more than one filter, an item must match all of them.

`bd show` prints a METADATA section. `bd show --json`, `bd list --json` and `bd export` include `metadata` when it is not empty, and imports keep it.

## Write rules

With a write rule, an item with a certain label must have a certain metadata key. It is for teams whose tools depend on that key being there.

```console
$ bd-lite rule set demo-shop --label release --key version --hint "Use the version from package.json"
$ bd create "Ship it" --labels release
Error: new bead: label "release" needs metadata key "version" with a value
Hint: Use the version from package.json
```

The create exits with code 1 and saves nothing. With `--meta version=1.2.0` it passes.

- `--values a,b,c` limits the key to those values. Without it any text that is not empty passes.
- `--hint` is optional.
- `bd-lite rule list <repo>` prints the rules as JSON.
- `bd-lite rule remove <repo> --label X --key Y` removes one.

When bd-lite checks a rule:

- On `bd create`, `bd update` and `bd label add`, and only when the write adds the label or touches the key.
- Items that broke the rule before it existed stay as they are, and other writes to them pass.
- Imports and switches skip the check.

Rules belong to a repo, and bd-lite deletes them when you remove the repo. The [HTTP API](/bd-lite/reference/http-api/) has the rule routes.

## Attachments

```bash
bd attach <id> <file>
```

An item takes PNG, JPEG, GIF, WebP, PDF and UTF-8 Markdown (`.md`) files, up to 10 MB per file. The server looks at the content of the file as well as its name. Two errors you can get:

```text
Error: unknown file type for "notes.txt": only PNG, JPEG, WebP, GIF, PDF and UTF-8 Markdown (.md) are allowed
Error: attachment "notes.md" already exists on demo-shop-sza: rename the file before attaching it
```

The other attachment commands:

- `bd show <id>` and `bd attachment list <id>` list the files of an item.
- `bd attachment get <id> <name> --out <path>` saves one. It refuses to overwrite a file unless you pass `--force`.
- `bd attachment remove <id> <name>` removes one.

You can also [add files on the board](/bd-lite/how-it-works/board/#attachments).

Attachments are in the database. [Backup](/bd-lite/guides/backup/) says which backups include them, and the [HTTP API](/bd-lite/reference/http-api/) has the attachment routes.

## Memories

A memory is a short fact about the repo. bd-lite saves it with the items. Agents get the memories [at the start of each session](/bd-lite/how-it-works/agents/#facts-for-later-sessions).

- `bd remember "fact"` saves one. `--key <key>` gives it a name. If you save with the same key again, the new text replaces the old one.
- `bd memories <word>` searches them.
- `bd forget <key>` removes one.