"""Key decoding and terminal restoration on Windows fakes and real POSIX terminals."""

import os
import signal
import sys
from types import SimpleNamespace
from unittest import mock

import pytest

from bd_lite.admin import key_input


@pytest.mark.parametrize(("keys", "expected"), [
    (["\x00", "H"], "up"), (["\xe0", "P"], "down"), (["\x00", "K"], "other"),
    ([" "], "space"), (["\r"], "enter"), (["\n"], "enter"), (["x"], "other"),
])
def test_windows_keys(keys, expected):
    fake = SimpleNamespace(getwch=mock.Mock(side_effect=keys))
    with mock.patch.dict(sys.modules, {"msvcrt": fake}), key_input.key_reader("win32") as read:
        assert read() == expected
    assert fake.getwch.call_count == len(keys)


@pytest.mark.parametrize(("key", "error"), [("\x03", KeyboardInterrupt), ("\x1a", EOFError)])
def test_windows_interrupt_and_eof(key, error):
    with mock.patch.dict(sys.modules, {"msvcrt": SimpleNamespace(getwch=lambda: key)}):
        with key_input.key_reader("win32") as read, pytest.raises(error):
            read()


@pytest.fixture
def terminal():
    pty = pytest.importorskip("pty")
    termios = pytest.importorskip("termios")
    try:
        master, slave = pty.openpty()
    except OSError as error:
        pytest.skip(f"pty is unavailable: {error}")
    try:
        saved = termios.tcgetattr(slave)
        with mock.patch.object(sys, "stdin", SimpleNamespace(fileno=lambda: slave)):
            yield master, slave, saved, termios
    finally:
        os.close(slave)
        os.close(master)


@pytest.mark.parametrize(("data", "expected"), [
    (b"\x1b[A", "up"), (b"\x1b[B", "down"), (b"\x1bOA", "up"), (b"\x1bOB", "down"),
    (b"\x1b[1;5A", "up"), (b"\x1b[12;3B", "down"), (b"\x1b[1;5C", "other"),
    (b"\x1b", "other"), (b"\x1b[", "other"), (b"\x1bO", "other"),
    (b"\x1bx", "other"), (b" ", "space"), (b"\r", "enter"), (b"\n", "enter"), (b"x", "other"),
])
def test_posix_keys_and_restore(terminal, data, expected):
    master, slave, saved, termios = terminal
    with key_input.key_reader("linux") as read:
        assert termios.tcgetattr(slave)[3] & termios.ISIG
        assert not termios.tcgetattr(slave)[3] & termios.ICANON
        os.write(master, data)
        assert read() == expected
    assert termios.tcgetattr(slave) == saved


def test_typed_ahead_input_is_kept_for_next_read(terminal):
    master, slave, saved, termios = terminal
    os.write(master, b"\nnext\n")
    with key_input.key_reader("linux") as read:
        assert read() == "enter"
    assert termios.tcgetattr(slave) == saved
    assert os.read(slave, 10) == b"next\n"


@pytest.mark.parametrize("error", [KeyboardInterrupt, RuntimeError])
def test_attributes_restored_on_interrupt_and_exception(terminal, error):
    _, slave, saved, termios = terminal
    with pytest.raises(error):
        with key_input.key_reader("darwin"):
            if error is KeyboardInterrupt:
                signal.raise_signal(signal.SIGINT)
            else:
                raise error("draw failed")
    assert termios.tcgetattr(slave) == saved


def test_posix_eof_key_restores_attributes(terminal):
    master, slave, saved, termios = terminal
    with pytest.raises(EOFError):
        with key_input.key_reader("linux") as read:
            os.write(master, b"\x04")
            read()
    assert termios.tcgetattr(slave) == saved


def test_posix_empty_read_is_eof(terminal):
    _, slave, saved, termios = terminal
    with pytest.raises(EOFError):
        with key_input.key_reader("linux") as read, mock.patch.object(os, "read", return_value=b""):
            read()
    assert termios.tcgetattr(slave) == saved
