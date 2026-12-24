# Several machines

One machine runs the server and has the data. Your other machines are clients that send their `bd` calls to it. There is no sync between machines.

You do two things: [pick a connection](#pick-a-connection) on the server machine, then [set up each client](#set-up-each-client).

The examples use the default address `127.0.0.1:8790`. Setup picks the next free port when 8790 is taken, so check `server_url` in `~/.bd-lite/config.json` on the server machine.

## Pick a connection

The API speaks plain HTTP and the installed server listens on loopback only. You choose how other machines reach it.

| Way | Good for | Encrypted | Token needed |
| --- | --- | --- | --- |
| [Tailscale serve](#tailscale-serve) | Your own machines and phone on one tailnet | Yes, by Tailscale | No, your tailnet controls access |
| [SSH tunnel](#ssh-tunnel) | A machine you can already SSH into | Yes, by SSH | No |
| [Listen on the network](#listen-on-the-network) | A trusted LAN, or behind your own HTTPS proxy | No | Yes, the server refuses to start without one |

## Tailscale serve

Setup does not touch Tailscale. Two steps on the server machine open the server to your tailnet. The server itself stays on loopback.

### 1. Map a port to the server

Map HTTPS port 2443 to the local server. Leave out `sudo` on Windows and macOS:

```bash
sudo tailscale serve --bg --https=2443 http://127.0.0.1:8790
```

### 2. Tell the server its tailnet name

Tailscale passes that name on as the Host header, and the server refuses a name it does not know with `host not allowed: <name>`. `tailscale serve status` shows the full name, such as `<machine>.<tailnet>.ts.net`. Run setup once with that name.

On Linux and macOS:

```bash
BD_LITE_ALLOWED_HOSTS=<machine>.<tailnet>.ts.net bd-lite setup --yes
```

In PowerShell on Windows:

```powershell
$env:BD_LITE_ALLOWED_HOSTS = "<machine>.<tailnet>.ts.net"
bd-lite setup --yes
Remove-Item Env:BD_LITE_ALLOWED_HOSTS
```

Setup saves the name and restarts the server. Later setups and upgrades keep it. Separate several names with a space. [Service files](/bd-lite/reference/admin-commands/#service-files) says where it is stored.

### Use it

On each client, use `https://<machine>.<tailnet>.ts.net:2443` as the server URL in [client setup](#set-up-each-client).

To open the board on a phone or another machine, print its link with the tailnet address:

```bash
bd-lite board start --base https://<machine>.<tailnet>.ts.net:2443
```

To remove the mapping on Linux, run `sudo tailscale serve --https=2443 off`. Leave out `sudo` on Windows and macOS.

## SSH tunnel

The server stays on loopback. On the client, replace `<server-login>` with your SSH login:

```bash
ssh -N -L 8790:127.0.0.1:8790 <server-login>
```

Leave the tunnel running and use `http://127.0.0.1:8790` as the server URL on the client.

The first port is on the client and the last one on the server. If the client port is busy, pick another local port and use that in the client URL.

Setup remembers that the server is elsewhere, so a later `bd-lite setup` on the tunnel client keeps this URL and starts no server there.

## Listen on the network

This way sends the token and your items over the wire without encryption. Use it on a network you trust, over a VPN, or with an HTTPS reverse proxy in front.

1. Create a [token](#token). Without one the server refuses to start: `refusing to listen on 0.0.0.0 without a token: put one in <token file> or listen on 127.0.0.1`.
2. Set `BD_LITE_ALLOWED_HOSTS` in the server's environment to the DNS name or IP address clients will use.
3. Stop the installed service and start the server by hand:

```bash
bd-lite stop
bd-lite-server serve --host 0.0.0.0
```

Use `0.0.0.0`, all IPv4 interfaces, since `bd` and the nightly backup on the server machine reach the server through `127.0.0.1`. `--host` defaults to `127.0.0.1`. `--port` defaults to the port in `server_url`, or 8790.

To keep a network listener running as a service, you manage that service yourself. There is no setup flag or environment variable for the listen address. The service files that setup installs run `serve` without `--host`, and setup rewrites them on each run. Setting allowed hosts alone does not change the listen address.

## Token

The server has no token by default. On loopback, over Tailscale or through an SSH tunnel you can leave it that way. There is one token for the whole server. bd-lite has no user accounts.

To set one:

1. Make a value:

```bash
python -c "print(__import__('secrets').token_urlsafe(32))"
```

2. Put only that value, on a single line, in the file `token` in the server folder, normally `~/.bd-lite/server/token`. `BD_LITE_HOME` moves that folder.
3. Keep the file readable by your user alone, for example `chmod 600 ~/.bd-lite/server/token` on Linux.
4. Restart the server. It reads the file once at start.
5. Give each client the same value as `token` in its `config.json`, the client on the server machine included. [Client setup](#set-up-each-client) can save it for you. On Linux and macOS, setup gives `config.json` mode 600 when there is a token in it.

With a token set:

- API calls need `Authorization: Bearer <token>` or a valid board cookie. Others get 401 with `token missing or wrong: set token in config.json to the server token`.
- `GET /api/health` still answers without credentials, with only `{"ok": true, "auth": "token"}`.
- `bd-lite status` on a client with a wrong token shows `token: missing or wrong`.
- The board opens through the login link that `bd-lite board start` prints. Treat a login link as a secret.

The login link, `/board/login?token=...&repo=...`, swaps the token for an HttpOnly, SameSite=Strict cookie. It then sends you to `/board` and keeps the repo. Without the cookie, `/board` answers 401 and tells you to use that command.

## Set up each client

Install bd-lite on the client as in [Install](/bd-lite/get-started/install/), then:

```bash
bd-lite setup --server-url <url>
```

This writes the client config and puts `bd` on PATH. It also connects the [AI tools](/bd-lite/how-it-works/agents/) you pick. It skips the server autostart, the backup job and the board question on a client. It ends with `Done. bd-lite uses the server at <url>.`, plus a warning when that server does not answer yet.

Setup asks for the token. Press Enter when the server has none. With `--yes` it asks nothing and takes the token from `BD_LITE_TOKEN`, or keeps the saved one:

```bash
BD_LITE_TOKEN=<server token> bd-lite setup --server-url <url> --yes
```

Check the connection with `bd-lite status`. `reachable: True` means the client finds the server. When the output also has a line `token: missing or wrong`, `bd` does not work yet: fix `token` in [the client config file](#the-client-config-file).

Running `bd-lite setup` again keeps the saved server and token.

### The client config file

Only setup reads `BD_LITE_TOKEN`. Normal `bd` calls read `token` from `~/.bd-lite/config.json`. `BD_LITE_CONFIG_HOME` moves that folder. `real_bd` and the repo `roots` list are in the same file. The connection fields look like this:

```json
{
  "server_url": "http://127.0.0.1:8790",
  "token": "<server token>"
}
```

Keep the other fields when you edit the file by hand. On Linux and macOS, run `chmod 600 ~/.bd-lite/config.json` after you add a token, so other users cannot read it.

To run the server on this machine after all, remove `server_url`, `server_elsewhere` and `token` from `config.json` and run `bd-lite setup`.

## Repo identity

The client names a repo by the folder name of its git root. It sends no path. A git worktree counts as its main checkout.

What that means for you:

- Clone a repo under the same folder name on each machine.
- Two unrelated repos with the same folder name would share one set of items on the server. Rename one of the folders before you register it.
- Register a new repo once, with `bd init` in its checkout. On the second machine the same folder name finds the existing registration, so do not run `bd init` again there.

The prefix for item IDs comes from the folder name. bd-lite replaces or drops characters other than letters, digits, `_` and `-`. `--prefix <prefix>` sets your own.

`bd-lite add-repo <name> <prefix>` registers a repo by name without a checkout. It imports no items. For a repo that already has beads data, use [Switching from beads](/bd-lite/guides/switching/). That page also explains how clients cache a repo's [mode](/bd-lite/guides/switching/#modes).

## Host and Origin checks

These checks protect a server on your own machine from web pages in your browser. You get a 403 from them when something is set up wrong.

| Answer | Cause | Fix |
| --- | --- | --- |
| `host not allowed: <name>` | The Host header is not `127.0.0.1`, `localhost`, `::1` or a name in `BD_LITE_ALLOWED_HOSTS` | Add the name as in [Tailscale serve](#tailscale-serve). Entries are host names or IP addresses without scheme or port, separated by spaces or commas |
| `missing X-BD-Lite header` | A write came without `X-BD-Lite: 1` | Send that header from your own scripts. `bd` does it for you |
| `origin not allowed: <origin>` | A write from a browser page on another origin | Open the board on an address the server knows, or add that host to `BD_LITE_ALLOWED_HOSTS` |

The exact rules:

- The host check stops DNS rebinding. It ignores the port in the Host header.
- A write with an Origin header passes when the Origin uses HTTP or HTTPS and equals the request Host, port included.
- For a host in `BD_LITE_ALLOWED_HOSTS` the port may differ.
- The server refuses a page on `127.0.0.1` at another port.
- The `bd` client sends no Origin header.

## Rare cases

A tunnel client that was set up with version 0.6.0 or older does not remember that the server is elsewhere. Run setup on it with `--server-url` once more.