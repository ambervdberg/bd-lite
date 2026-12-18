"""HTTP calls from the client to the server, plain http.client so `bd` starts fast.

urllib.request is avoided on purpose: it builds an SSL context (about 40 ms on Windows) and reads proxy
settings, and a loopback call needs neither.
"""

import http.client
import json
import urllib.parse

TIMEOUT_SECONDS = 30
NOT_JSON = "bd-lite server sent a body that is not JSON"


class Unreachable(Exception):
    def __init__(self, url: str):
        super().__init__(url)
        self.url = url


class ApiError(Exception):
    def __init__(self, status: int, error: str, exit_code: int, stderr: list[str], json_body: object):
        super().__init__(error)
        self.status = status
        self.error = error
        self.exit_code = exit_code
        self.stderr = stderr
        self.json_body = json_body


class Api:
    def __init__(self, base_url: str, token: str = ""):
        self.base_url = base_url.rstrip("/")
        self.token = token

    def _query(self, path: str, params: dict | None) -> str:
        pairs = []
        for key, value in (params or {}).items():
            for item in value if isinstance(value, list) else [value]:
                if item is None or item is False or item == "":
                    continue
                pairs.append((key, "1" if item is True else str(item)))
        return path + ("?" + urllib.parse.urlencode(pairs) if pairs else "")

    def _send(self, method: str, path_and_query: str, body: bytes | None = None, content_type: str = "") -> bytes:
        headers = {"Content-Type": content_type, "X-BD-Lite": "1"} if body is not None else {}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        host = urllib.parse.urlsplit(self.base_url)
        if host.scheme not in ("http", "https") or not host.hostname:
            raise ApiError(0, f"bd-lite server url {self.base_url!r} needs http:// or https:// and a host", 1, [], None)
        if host.scheme == "https":
            # Lazy: the ssl context costs start time, and the usual loopback http call never needs it.
            connection = http.client.HTTPSConnection(host.hostname, host.port or 443, timeout=TIMEOUT_SECONDS)
        else:
            connection = http.client.HTTPConnection(host.hostname, host.port or 80, timeout=TIMEOUT_SECONDS)
        try:
            try:
                connection.connect()
            except TimeoutError:
                raise Unreachable(self.base_url) from None
            try:
                connection.request(method, host.path + path_and_query, body=body, headers=headers)
                response = connection.getresponse()
                raw = response.read()
            finally:
                connection.close()
        except TimeoutError:
            message = f"bd-lite server did not answer in {TIMEOUT_SECONDS} s"
            if method == "POST":
                # The server got the call and did not answer in time, so a write may have gone through.
                message += ", the write may be saved: check before retrying"
            raise ApiError(0, message, 1, [], None) from None
        except (http.client.HTTPException, OSError):
            raise Unreachable(self.base_url) from None
        if response.status < 400:
            return raw
        try:
            error_body = json.loads(raw)
        except ValueError:
            error_body = {"error": raw.decode("utf-8", "replace") or f"HTTP {response.status}"}
        if not isinstance(error_body, dict):
            raise ApiError(response.status, NOT_JSON, 1, [], None)
        raise ApiError(response.status, error_body.get("error") or "", int(error_body.get("exit") or 1),
                       list(error_body.get("stderr") or []), error_body.get("json"))

    @staticmethod
    def _parse(raw: bytes) -> object:
        try:
            return json.loads(raw)
        except ValueError:
            raise ApiError(200, NOT_JSON, 1, [], None) from None

    def get(self, path: str, params: dict | None = None) -> object:
        return self._parse(self._send("GET", self._query(path, params)))

    def get_text(self, path: str, params: dict | None = None) -> str:
        return self._send("GET", self._query(path, params)).decode("utf-8")

    def get_bytes(self, path: str, params: dict | None = None) -> bytes:
        return self._send("GET", self._query(path, params))

    def post(self, path: str, body: dict) -> object:
        return self._parse(self._send("POST", path, json.dumps(body).encode("utf-8"), "application/json"))

    def post_text(self, path: str, text: str) -> object:
        return self._parse(self._send("POST", path, text.encode("utf-8"), "text/plain; charset=utf-8"))
