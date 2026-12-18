"""Errors the API turns into bd's message and exit code."""


class BdError(Exception):
    def __init__(self, message: str, *, exit_code: int = 1, stderr: list[str] | None = None,
                 status: int = 400, json_body: dict | None = None):
        super().__init__(message)
        self.message = message
        self.exit_code = exit_code
        self.stderr = stderr or []
        self.status = status
        self.json_body = json_body


class ReadOnly(BdError):
    def __init__(self):
        super().__init__("tracker is read-only (a switch is running or writes are off), retry later. With no switch running, run: bd-lite writable on", status=409)


class InBeadsMode(BdError):
    """A write to a repo whose mode on the server is beads. The client reads `json.mode` and hands the call to beads."""

    def __init__(self, repo: str):
        super().__init__(f"{repo} is in beads mode, bd-lite does not take writes for it", status=409,
                         json_body={"mode": "beads"})


class NotFound(BdError):
    def __init__(self, issue_id: str):
        super().__init__(f'no issue found matching "{issue_id}"', status=404)
        self.issue_id = issue_id
