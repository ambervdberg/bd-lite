"""List navigation, wrapping and console escape support use fakes."""

import ctypes
import os
from types import SimpleNamespace
from unittest import mock

import pytest

from bd_lite.admin import tool_list


def choose(keys, *, on=None, columns=80, term="xterm"):
    out = []
    with mock.patch.dict(os.environ, {"TERM": term}):
        chosen = tool_list.choose(["Claude Code", "Codex"], {"Claude Code"} if on is None else on,
                                  iter(keys).__next__, platform="linux", width=lambda: columns, write=out.append)
    return chosen, "".join(out)


def test_initial_list_and_enter():
    chosen, text = choose(["enter"])
    assert chosen == {"Claude Code"}
    assert text == ("Which AI tools do you want to use with bd-lite?\n> [x] Claude Code\n  [ ] Codex\n"
                    "Space to switch on or off, Enter to continue\n\n")


def test_switches_navigation_stops_at_ends_and_other_keys_do_not_draw():
    chosen, text = choose(["up", "other", "space", "down", "down", "space", "up", "enter"])
    assert chosen == {"Codex"}
    assert text.count("Which AI tools") == 5
    assert text.count("\x1b[4A\r\x1b[J") == 4
    assert "> [ ] Claude Code" in text
    assert "> [x] Codex" in text


@pytest.mark.parametrize("term", ["dumb", ""])
def test_plain_console_prints_again_without_escapes(term):
    chosen, text = choose(["space", "enter"], term=term)
    assert chosen == set()
    assert "\x1b" not in text
    assert text.count("Which AI tools") == 2


def test_unset_term_has_no_escape_codes():
    with mock.patch.dict(os.environ):
        os.environ.pop("TERM", None)
        with tool_list.terminal_codes("linux") as codes:
            assert not codes


def test_narrow_window_counts_wrapped_rows_and_rereads_width():
    out = []
    widths = iter([12, 9])
    with mock.patch.dict(os.environ, {"TERM": "xterm"}):
        tool_list.choose(["Claude Code", "Codex"], set(), iter(["space", "enter"]).__next__,
                         width=lambda: next(widths), platform="linux", write=out.append)
    first_rows = out[0].splitlines()
    assert all(len(line) <= 11 for line in first_rows)
    assert out[1] == f"\x1b[{len(first_rows)}A\r\x1b[J"
    assert all(len(line) <= 8 for line in out[2].splitlines())
    assert len(first_rows) > 4


def test_no_tools_prints_nothing():
    write = mock.Mock()
    assert tool_list.choose([], set(), mock.Mock(), write=write) == set()
    write.assert_not_called()


def kernel_fake(*, get=True, set_mode=True):
    def get_console(handle, old):
        old._obj.value = 2
        return get
    return SimpleNamespace(GetStdHandle=mock.Mock(return_value=123),
                           GetConsoleMode=mock.Mock(side_effect=get_console),
                           SetConsoleMode=mock.Mock(return_value=set_mode))


def test_windows_enables_virtual_terminal_and_restores_on_exception():
    kernel = kernel_fake()
    with mock.patch.object(ctypes, "windll", SimpleNamespace(kernel32=kernel), create=True):
        with pytest.raises(RuntimeError):
            with tool_list.terminal_codes("win32") as enabled:
                assert enabled
                raise RuntimeError("draw failed")
    assert kernel.SetConsoleMode.call_args_list == [mock.call(123, 6), mock.call(123, 2)]


@pytest.mark.parametrize(("get", "set_mode"), [(False, True), (True, False)])
def test_windows_falls_back_when_console_mode_fails(get, set_mode):
    kernel = kernel_fake(get=get, set_mode=set_mode)
    out = []
    with mock.patch.object(ctypes, "windll", SimpleNamespace(kernel32=kernel), create=True):
        tool_list.choose(["Codex"], set(), iter(["space", "enter"]).__next__, platform="win32", write=out.append)
    assert "\x1b" not in "".join(out)
    assert "".join(out).count("Which AI tools") == 2
    assert kernel.SetConsoleMode.call_count == int(get)
