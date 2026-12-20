"""Board upgrades use fake processes and isolated log folders."""

import os
import subprocess
import sys
from pathlib import Path
from unittest import mock

import pytest

from bd_lite import VERSION
from bd_lite.server import board_upgrade
from bd_lite.server.errors import BdError


@pytest.fixture(autouse=True)
def isolated_upgrade(tmp_path):
    with mock.patch.dict(os.environ, {"BD_LITE_HOME": str(tmp_path / "server"),
                                      "BD_LITE_CONFIG_HOME": str(tmp_path / "client")}), \
            mock.patch.object(board_upgrade, "_process", None):
        yield


def start(**kwargs):
    popen = mock.Mock(return_value=mock.Mock(poll=mock.Mock(return_value=None)))
    result = board_upgrade.start(popen=popen, editable=lambda: False, environ={"PATH": "/bin"},
                                 **kwargs)
    return result, popen


def test_command_environment_log_and_cwd():
    result, popen = start(platform="darwin")
    assert popen.call_args.args[0] == [sys.executable, "-m", "bd_lite.admin.cli", "upgrade"]
    options = popen.call_args.kwargs
    assert options["cwd"] == Path.home()
    assert options["env"] == {"PATH": str(Path.home() / ".local" / "bin") + os.pathsep + "/bin",
                              "BD_LITE_UPGRADE_LOG": str(board_upgrade.log_path())}
    assert options["start_new_session"] is True
    assert "creationflags" not in options
    assert options["stdin"] == subprocess.DEVNULL
    assert options["stderr"] == subprocess.STDOUT
    assert options["stdout"].closed
    assert Path(options["stdout"].name) == board_upgrade.log_path()
    assert result == {"started": True, "log": board_upgrade.shown_log_path()}


@pytest.mark.parametrize("inside_home", [True, False])
def test_shown_log_path_uses_tilde_only_inside_home(tmp_path, inside_home):
    home = tmp_path / "home"
    server = (home if inside_home else tmp_path / "home-other") / ".bd-lite" / "server"
    with mock.patch.object(Path, "home", return_value=home), \
            mock.patch.dict(os.environ, {"BD_LITE_HOME": str(server)}):
        result, popen = start(platform="darwin")
        expected = os.path.join("~", ".bd-lite", "server", "logs", "upgrade.log") if inside_home else str(
            server / "logs" / "upgrade.log")
        assert result == {"started": True, "log": expected}
        assert popen.call_args.kwargs["env"]["BD_LITE_UPGRADE_LOG"] == str(server / "logs" / "upgrade.log")


def test_path_is_not_duplicated_and_input_environment_is_kept():
    path = os.pathsep.join(["/other", str(Path.home() / ".local" / "bin"), "/bin"])
    environ = {"PATH": path, "EXTRA": "kept"}
    popen = mock.Mock()
    board_upgrade.start(popen=popen, platform="darwin", editable=lambda: False, environ=environ)
    assert popen.call_args.kwargs["env"] == {**environ, "BD_LITE_UPGRADE_LOG": str(board_upgrade.log_path())}
    assert environ == {"PATH": path, "EXTRA": "kept"}


@pytest.mark.parametrize("invocation, systemd, prefix", [
    (True, "/bin/systemd-run", ["systemd-run", "--user", "--scope", "--quiet", "--"]),
    (True, None, []),
    (False, "/bin/systemd-run", []),
])
def test_linux_systemd_scope(invocation, systemd, prefix):
    popen = mock.Mock()
    board_upgrade.start(popen=popen, platform="linux", editable=lambda: False,
                        environ={"INVOCATION_ID": "unit"} if invocation else {},
                        which=lambda name: systemd if name == "systemd-run" else None)
    assert popen.call_args.args[0] == prefix + [sys.executable, "-m", "bd_lite.admin.cli", "upgrade"]
    assert popen.call_args.kwargs["start_new_session"] is True


def test_windows_detaches_without_a_new_session():
    with mock.patch.object(subprocess, "DETACHED_PROCESS", 8, create=True), \
            mock.patch.object(subprocess, "CREATE_NEW_PROCESS_GROUP", 512, create=True):
        _, popen = start(platform="win32")
    assert popen.call_args.kwargs["creationflags"] == 520
    assert "start_new_session" not in popen.call_args.kwargs


def test_running_upgrade_is_refused_without_truncating_log():
    start(platform="linux")
    board_upgrade.log_path().write_text("still running", encoding="utf-8")
    with pytest.raises(BdError) as caught:
        start(platform="linux")
    assert caught.value.status == 409
    assert board_upgrade.log_path().read_text(encoding="utf-8") == "still running"


def test_editable_install_is_refused():
    popen = mock.Mock()
    with pytest.raises(BdError) as caught:
        board_upgrade.start(popen=popen, editable=lambda: True)
    assert caught.value.status == 409
    assert caught.value.message == "this is an editable install: run bd-lite upgrade <tag> on the server"
    popen.assert_not_called()


def test_log_is_truncated_on_a_new_start():
    _, popen = start(platform="darwin")
    popen.return_value.poll.return_value = 0
    board_upgrade.log_path().write_text("old log", encoding="utf-8")
    start(platform="darwin")
    assert board_upgrade.log_path().read_text(encoding="utf-8") == ""


def test_windows_handoff_refuses_a_second_start():
    _, popen = start(platform="win32")
    popen.return_value.poll.return_value = 0
    with pytest.raises(BdError) as caught:
        start(platform="win32")
    assert caught.value.status == 409


@pytest.mark.parametrize("platform, code, running", [
    ("win32", None, True), ("win32", 0, True), ("win32", 1, False),
    ("linux", None, True), ("linux", 0, False), ("linux", 1, False),
])
def test_running_includes_windows_handoff(platform, code, running):
    assert board_upgrade.is_running(platform) is False
    board_upgrade._process = mock.Mock(poll=mock.Mock(return_value=code))
    assert board_upgrade.is_running(platform) is running


def test_state_missing_log_and_tail_with_invalid_utf8():
    assert board_upgrade.state() == {"running": False, "version": VERSION, "log": ""}
    board_upgrade._process = mock.Mock(poll=mock.Mock(return_value=None))
    board_upgrade.log_path().parent.mkdir(parents=True)
    board_upgrade.log_path().write_bytes(b"old\n" * 5 + b"recent\n" * 19 + b"last \xff\n")
    assert board_upgrade.state() == {"running": True, "version": VERSION,
                                      "log": "recent\n" * 19 + "last \ufffd\n"}
