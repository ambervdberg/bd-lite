"""`bd-lite-server`: the HTTP server around Api, one thread per request."""

import argparse
import logging
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

from .. import VERSION
from ..client import settings
from . import auth, backup, paths, restore, run_log, update_check, writes
from .api import Api, error_response
from .db import Db
from .errors import BdError

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = settings.DEFAULT_PORT
MAX_BODY = 16 * 1024 * 1024


class Handler(BaseHTTPRequestHandler):
    server_version = "bd-lite"

    def _dispatch(self, method: str) -> None:
        url = urlsplit(self.path)
        length = int(self.headers.get("Content-Length") or 0)
        if length < 0 or length > MAX_BODY:
            self.close_connection = True
            response = error_response(BdError("request body exceeds the 16 MB cap", status=413))
        else:
            body = self.rfile.read(length) if length else b""
            response = self.server.api.handle(method, url.path, parse_qs(url.query, keep_blank_values=True), self.headers, body)
        if response.stream is not None:
            self.close_connection = True
            try:
                self.connection.settimeout(30)
                self.send_response(response.status)
                self.send_header("Content-Type", response.content_type)
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Accel-Buffering", "no")
                for name, value in response.headers.items():
                    self.send_header(name, value)
                self.end_headers()
                for chunk in response.stream:
                    self.wfile.write(chunk)
                    self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, TimeoutError):
                pass
            finally:
                response.stream.close()
            return
        self.send_response(response.status)
        self.send_header("Content-Type", response.content_type)
        self.send_header("Content-Length", str(len(response.body)))
        self.send_header("Cache-Control", "no-store")
        for name, value in response.headers.items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(response.body)

    def do_GET(self) -> None:
        self._dispatch("GET")

    def do_POST(self) -> None:
        self._dispatch("POST")

    def log_message(self, format: str, *args) -> None:
        logging.getLogger("bd_lite.server").debug(format, *args)


class Server(ThreadingHTTPServer):
    daemon_threads = True
    # A second server on the same port must fail, not share it.
    # Linux/macOS: SO_REUSEADDR permits restarts during TIME_WAIT but refuses a second live listener.
    # Windows: SO_REUSEADDR lets two listeners share a port, so keep it off.
    allow_reuse_address = settings.REUSE_ADDRESS
    # tailscale serve opens one backend connection per HTTP/2 stream, so the board's two list reads per repo
    # arrive at once. The default queue of 5 made Windows reset the rest, and the phone got empty 502s.
    request_queue_size = 128

    def server_close(self) -> None:
        if hasattr(self, "api"):
            self.api.db.notifier.close()
        super().server_close()


def make_server(db: Db, host: str = DEFAULT_HOST, port: int = DEFAULT_PORT, token: str = "") -> Server:
    """A server on host:port. Raises auth.BindRefused for a network host with no token, before it binds."""
    auth.check_bind(host, token)
    server = Server((host, port), Handler)
    server.api = Api(db, token)
    return server


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="bd-lite-server")
    parser.add_argument("--version", action="version", version=f"bd-lite {VERSION}")
    commands = parser.add_subparsers(dest="command")
    serve = commands.add_parser("serve", help="run the HTTP server (the default)")
    serve.add_argument("--host", default=DEFAULT_HOST)
    serve.add_argument("--port", type=int, help="default: the port in config.json server_url")
    commands.add_parser("backup", help="copy tracker.db and each repo's JSONL to the backups folder and targets")
    restore_backup = commands.add_parser("restore-backup", help="check a backup, then put it in place of tracker.db")
    restore_backup.add_argument("file", help="a backup tracker.db, or a backup day folder holding one")
    restore_backup.add_argument("--yes", action="store_true", help="restore without asking")
    args = parser.parse_args(argv)
    # First, before anything prints: under pythonw there is no stdout (see run_log).
    run_log.redirect_output(args.command or "serve")
    if args.command == "backup":
        return backup.main()
    if args.command == "restore-backup":
        return restore.main(args.file, yes=args.yes)
    if args.command in (None, "serve"):
        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
        port = args.port if getattr(args, "port", None) is not None else settings.server_port()
        host, token = getattr(args, "host", DEFAULT_HOST), auth.read_token()
        db = Db(paths.db_path())
        db.write(writes.apply_board_startup)
        try:
            server = make_server(db, host, port, token)
        except auth.BindRefused as error:
            db.close()
            print(f"bd-lite-server: {error}", file=sys.stderr)
            return 2
        logging.getLogger("bd_lite.server").info("bd-lite server on %s:%s, db %s, token %s", *server.server_address[:2],
                                                 db.path, "on" if token else "off")
        try:
            update_check.start(db)
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            server.server_close()
            db.close()
        return 0
    parser.error(f"unknown command: {args.command}")
    return 2


if __name__ == "__main__":
    sys.exit(main())
