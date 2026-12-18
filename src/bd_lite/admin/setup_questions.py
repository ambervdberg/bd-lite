"""Questions asked before setup changes any files."""

import getpass
from collections.abc import Callable

from ..client import console
from . import key_input, tool_list


class Asker:
    def __init__(self, assume_yes: bool, read: Callable[[str], str] = input,
                 read_secret: Callable[[str], str] = getpass.getpass):
        self.assume_yes, self.read, self.read_secret = assume_yes, read, read_secret

    def yes_no(self, question: str, default: bool | None) -> bool | None:
        if self.assume_yes:
            return default
        hint = "y/n, Enter keeps it as it is" if default is None else "Y/n" if default else "y/N"
        while True:
            answer = self.read(f"{question} [{hint}] ").strip().lower()
            if not answer or answer in ("y", "yes", "n", "no"):
                console.out("\n")
                return default if not answer else answer in ("y", "yes")

    def secret(self, question: str, default: str) -> str:
        if self.assume_yes:
            return default
        hint = " [keep the saved one]" if default else " [none]"
        answer = self.read_secret(f"{question}{hint} ").strip() or default
        console.out("\n")
        return answer

    def tools(self, names: list[str], on: set[str], platform: str) -> set[str]:
        if self.assume_yes or not names:
            return on
        with key_input.key_reader(platform) as read_key:
            return tool_list.choose(names, on, read_key, platform=platform)
