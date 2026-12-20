"""Read development versions from fake checkout files without running git."""

from pathlib import Path
from unittest import mock

import pytest

from bd_lite import dev_suffix

SHA = "abc1234567890123456789012345678901234567"


@pytest.fixture
def package_dir(tmp_path):
    package = tmp_path / "src" / "bd_lite"
    package.mkdir(parents=True)
    return package


def test_no_git_entry(package_dir):
    assert dev_suffix(package_dir) == ""


def test_detached_head(package_dir):
    gitdir = package_dir.parents[1] / ".git"
    gitdir.mkdir()
    (gitdir / "HEAD").write_text(SHA + "\n", encoding="utf-8")
    assert dev_suffix(package_dir) == "+gabc1234"


@pytest.mark.parametrize("packed", [False, True])
def test_head_ref(package_dir, packed):
    gitdir = package_dir.parents[1] / ".git"
    gitdir.mkdir()
    (gitdir / "HEAD").write_text("ref: refs/heads/develop\n", encoding="utf-8")
    if packed:
        (gitdir / "packed-refs").write_text(
            f"# pack-refs with: peeled fully-peeled sorted\n{SHA} refs/heads/develop\n^{SHA}\n",
            encoding="utf-8")
    else:
        ref = gitdir / "refs" / "heads" / "develop"
        ref.parent.mkdir(parents=True)
        ref.write_text(SHA + "\n", encoding="utf-8")
    assert dev_suffix(package_dir) == "+gabc1234"


@pytest.mark.parametrize("packed", [False, True])
def test_worktree_relative_gitdir_and_commondir(package_dir, packed):
    root = package_dir.parents[1]
    common = root / "git-common"
    gitdir = common / "worktrees" / "checkout"
    gitdir.mkdir(parents=True)
    (root / ".git").write_text("gitdir: git-common/worktrees/checkout\n", encoding="utf-8")
    (gitdir / "commondir").write_text("../..\n", encoding="utf-8")
    (gitdir / "HEAD").write_text("ref: refs/heads/develop\n", encoding="utf-8")
    if packed:
        (common / "packed-refs").write_text(f"{SHA} refs/heads/develop\n", encoding="utf-8")
    else:
        ref = common / "refs" / "heads" / "develop"
        ref.parent.mkdir(parents=True)
        ref.write_text(SHA + "\n", encoding="utf-8")
    assert dev_suffix(package_dir) == "+gabc1234"


@pytest.mark.parametrize("failure", ["missing", "unreadable", "invalid"])
def test_unreadable_commit(package_dir, failure):
    gitdir = package_dir.parents[1] / ".git"
    gitdir.mkdir()
    (gitdir / "HEAD").write_text("ref: refs/heads/missing\n", encoding="utf-8")
    if failure == "unreadable":
        with mock.patch.object(Path, "read_text", side_effect=["ref: refs/heads/missing\n", OSError("unreadable ref")]):
            assert dev_suffix(package_dir) == "+dev"
    else:
        if failure == "invalid":
            (gitdir / "HEAD").write_text("not a commit\n", encoding="utf-8")
        assert dev_suffix(package_dir) == "+dev"
