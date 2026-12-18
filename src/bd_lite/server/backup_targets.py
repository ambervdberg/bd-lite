"""Where a backup folder goes after the local copy: Azure Blob, S3-style storage or a private git repo.

Each sender takes the day folder and the backup.env values. Azure and S3 need an extra
(`bd-lite[azure]`, `bd-lite[s3]`) and import it inside the sender, so the base install and `bd` never pay for it.
"""

import os
import shutil
import subprocess
from pathlib import Path

from ..proc import NO_WINDOW
from . import paths

EXTRA_MODULES = {"azure": "azure.storage.blob", "s3": "boto3"}
AZURE_CONTAINER = "bd-lite-backup"
S3_DEFAULT_PREFIX = "bd-lite-backup"
GIT_DEFAULT_BRANCH = "main"
GIT_TIMEOUT = 120
# The git target commits as bd-lite, so a machine with no git identity still backs up.
# GIT_TERMINAL_PROMPT=0: a remote that wants a password fails at once instead of waiting at 03:30.
GIT_ENV = {"GIT_TERMINAL_PROMPT": "0", "GIT_AUTHOR_NAME": "bd-lite", "GIT_AUTHOR_EMAIL": "bd-lite@localhost",
           "GIT_COMMITTER_NAME": "bd-lite", "GIT_COMMITTER_EMAIL": "bd-lite@localhost",
           # A user's commit signing would wait for a key or a PIN nobody types at 03:30.
           "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "commit.gpgsign", "GIT_CONFIG_VALUE_0": "false"}


class MissingExtra(Exception):
    """A target is set in backup.env, but its package is not installed."""


def _extra(name: str) -> MissingExtra:
    return MissingExtra(f"the {name} target needs the {name} extra: uv tool install 'bd-lite[{name}]'")


def send_azure(folder: Path, env: dict[str, str]) -> None:
    """Upload each file of `folder` as `<folder name>/<file name>` into the Azure container."""
    try:
        from azure.storage.blob import BlobServiceClient
    except ImportError:
        raise _extra("azure") from None
    client = BlobServiceClient.from_connection_string(env["AZURE_STORAGE_CONNECTION_STRING"])
    container = client.get_container_client(AZURE_CONTAINER)
    for file in sorted(folder.iterdir()):
        with file.open("rb") as handle:
            container.upload_blob(f"{folder.name}/{file.name}", handle, overwrite=True)


def send_s3(folder: Path, env: dict[str, str]) -> None:
    """Upload each file of `folder` as `<prefix>/<folder name>/<file name>` into the S3 bucket.

    S3_ENDPOINT_URL points at R2, B2 or MinIO. Without it boto3 talks to AWS.
    """
    try:
        import boto3
    except ImportError:
        raise _extra("s3") from None
    client = boto3.client(
        "s3",
        endpoint_url=env.get("S3_ENDPOINT_URL") or None,
        region_name=env.get("S3_REGION") or None,
        aws_access_key_id=env.get("S3_ACCESS_KEY_ID") or None,
        aws_secret_access_key=env.get("S3_SECRET_ACCESS_KEY") or None,
    )
    prefix = (env.get("S3_PREFIX") or S3_DEFAULT_PREFIX).strip("/")
    for file in sorted(folder.iterdir()):
        client.upload_file(str(file), env["S3_BUCKET"], f"{prefix}/{folder.name}/{file.name}")


def _git(args: list[str], cwd: Path | None = None) -> subprocess.CompletedProcess:
    """Run git without a console window or a password prompt. Raises with git's own error text."""
    done = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, timeout=GIT_TIMEOUT,
                          env={**os.environ, **GIT_ENV}, creationflags=NO_WINDOW)
    if done.returncode != 0:
        raise RuntimeError(f"git {args[0]} failed: {(done.stderr or done.stdout).strip()}")
    return done


def send_git(folder: Path, env: dict[str, str]) -> None:
    """Commit the folder's JSONL files to GIT_REMOTE and push. Never tracker.db.

    The clone lives in BD_LITE_HOME/backup-git. It starts each run from the remote branch, so a push
    from another machine never blocks this one. A repo gone from the tracker leaves the git repo too.
    """
    remote = env["GIT_REMOTE"]
    branch = env.get("GIT_BRANCH") or GIT_DEFAULT_BRANCH
    clone = paths.backup_git_dir()
    if not (clone / ".git").is_dir():
        shutil.rmtree(clone, ignore_errors=True)
        clone.mkdir(parents=True)
        _git(["init", "-q"], clone)
        _git(["remote", "add", "origin", remote], clone)
    else:
        _git(["remote", "set-url", "origin", remote], clone)
    _git(["fetch", "-q", "origin"], clone)
    has_branch = _git(["ls-remote", "--heads", "origin", branch], clone).stdout.strip() != ""
    if has_branch:
        _git(["checkout", "-q", "-B", branch, f"origin/{branch}"], clone)
        _git(["reset", "-q", "--hard", f"origin/{branch}"], clone)
    else:
        _git(["checkout", "-q", "--orphan", branch], clone)
    for old in clone.glob("*.jsonl"):
        old.unlink()
    for file in sorted(folder.glob("*.jsonl")):
        shutil.copyfile(file, clone / file.name)
    _git(["add", "-A", "."], clone)
    changed = _git(["status", "--porcelain"], clone).stdout.strip() != ""
    if not changed and has_branch:
        return
    # A new branch needs a first commit to push, even when no repo is registered yet.
    _git(["commit", "-q", "--allow-empty", "-m", f"backup {folder.name}"], clone)
    _git(["push", "-q", "origin", f"HEAD:refs/heads/{branch}"], clone)
