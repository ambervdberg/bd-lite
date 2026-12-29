"""Run golden_steps.STEPS against bd-lite and compare with what bd 1.3.1 printed.

A failing step means bd-lite differs from bd: fix bd-lite, never the fixture. A step that cannot match goes
in KNOWN_DIFFERENCES with the reason, so the gap stays visible.
"""

import json
import re
from pathlib import Path
from unittest import mock

import golden_steps
from helpers import ClientCase

GOLDEN = Path(__file__).parent / "golden"
IGNORED_KEYS = {"lease_expires_at", "heartbeat_at", "revision", "hint"}
KNOWN_DIFFERENCES = {
    "ready_none_text": "The empty ready message no longer assumes every issue is blocked by a dependency.",
    "stats": "The summary also counts issues with status blocked.",
    "stats_text": "The summary lists all five statuses separately from dependency blocking.",
}

_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
_STAMP = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?Z")
_MINUTE = re.compile(r"\d{4}-\d\d-\d\d \d\d:\d\d")
_DAY = re.compile(r"\d{4}-\d\d-\d\d")
_EVENT_KEYS = {"seq", "ts", "op", "issue_id", "issue"}
_EVENT_OPS = {"create", "update", "close", "comment", "dep_add", "dep_remove"}


def normalize(text: str, ids: dict[str, str]) -> str:
    for name, real in sorted(ids.items(), key=lambda pair: -len(pair[1])):
        text = re.sub(re.escape(real) + r"(?![0-9a-z])", "{" + name + "}", text)
    for pattern, mark in ((_UUID, "<uuid>"), (_STAMP, "<ts>"), (_MINUTE, "<minute>"), (_DAY, "<day>")):
        text = pattern.sub(mark, text)
    return text


def _drop(value):
    if isinstance(value, dict):
        return {k: _drop(v) for k, v in value.items() if k not in IGNORED_KEYS}
    if isinstance(value, list):
        return [_drop(v) for v in value]
    return value


def _shape(value):
    if isinstance(value, dict):
        return {k: _shape(v) for k, v in value.items()}
    return type(value).__name__


def _lines(text: str) -> list[dict]:
    return [json.loads(line) for line in text.splitlines() if line.strip()]


def _plain_events(text: str) -> list[tuple]:
    return [(e["op"], e["issue_id"], (e.get("dep") or {}).get("kind"), (e.get("dep") or {}).get("target"),
             (e.get("comment") or {}).get("text")) for e in _lines(text) if e["op"] != "update"]


def _check_text(case, want, got):
    case.assertEqual(got["out"], want["out"])


def _check_json(case, want, got):
    case.assertEqual(_drop(json.loads(got["out"])) if got["out"].strip() else None,
                     _drop(json.loads(want["out"])) if want["out"].strip() else None)


def _check_ids(case, want, got):
    case.assertEqual([i["id"] for i in json.loads(got["out"])], [i["id"] for i in json.loads(want["out"])])


def _check_keys(case, want, got):
    case.assertEqual(_shape(json.loads(got["out"])), _shape(json.loads(want["out"])))


def _check_error(case, want, got):
    case.assertEqual(got["err"].rstrip(), want["err"].rstrip())


def _check_events(case, want, got):
    for event in _lines(got["out"]):
        case.assertTrue(_EVENT_KEYS <= set(event), event)
        case.assertIn(event["op"], _EVENT_OPS)
        case.assertEqual(event["issue"]["id"], event["issue_id"])
    case.assertEqual(_plain_events(got["out"]), _plain_events(want["out"]))


def _check_jsonl(case, want, got):
    def by_key(text):
        return sorted((_drop(r) for r in _lines(text)), key=lambda r: r.get("id") or r.get("key"))
    case.assertEqual(by_key(got["out"]), by_key(want["out"]))


def _check_jsonl_valid(case, want, got):
    _lines(got["out"])


def _check_exit(case, want, got):
    pass


CHECKS = {"text": _check_text, "json": _check_json, "ids": _check_ids, "keys": _check_keys, "error": _check_error,
          "events": _check_events, "jsonl": _check_jsonl, "jsonl_valid": _check_jsonl_valid, "exit": _check_exit}


def _recorded(name: str, ids: dict[str, str]) -> dict:
    read = lambda suffix: (GOLDEN / f"{name}{suffix}").read_bytes().decode("utf-8")  # noqa: E731
    return {"out": normalize(read(".out"), ids), "err": normalize(read(".err"), ids), "exit": int(read(".exit").strip())}


class GoldenTest(ClientCase):
    def test_bd_lite_answers_like_bd(self):
        for name, body in golden_steps.FILES.items():
            target = self.repo_dir / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(body, encoding="utf-8", newline="\n")
        recorded_ids = json.loads((GOLDEN / "ids.json").read_text(encoding="utf-8"))
        # bd's text list sorts by id, so bd-lite mints the recorded ids to get the same order. Children get dotted ids.
        minted = iter(recorded_ids[s.capture] for s in golden_steps.STEPS if s.capture and "--parent" not in s.args)
        patch = mock.patch("bd_lite.server.ids.new_id", lambda conn, prefix, *, ephemeral=False: next(minted))
        patch.start()
        self.addCleanup(patch.stop)
        ours: dict[str, str] = {}
        for step in golden_steps.STEPS:
            out, err, code = self.bd(*golden_steps.fill(step.args, ours), stdin=step.stdin.encode("utf-8"))
            if step.capture:
                ours[step.capture] = golden_steps.capture_id(out)
            if step.name in KNOWN_DIFFERENCES:
                continue
            with self.subTest(step=step.name, check=step.check):
                want = _recorded(step.name, recorded_ids)
                got = {"out": normalize(out, ours), "err": normalize(err, ours), "exit": code}
                self.assertEqual(got["exit"], want["exit"], f"stderr: {err}")
                # Exit-only steps print bd-lite's own text by design, so only they may differ on stderr.
                if want["err"].strip() or step.check != "exit":
                    self.assertEqual(got["err"].rstrip(), want["err"].rstrip(), "stderr")
                kind, _, count = step.check.partition(":")
                if kind == "head":
                    self.assertEqual(got["out"].splitlines()[:int(count)], want["out"].splitlines()[:int(count)])
                else:
                    CHECKS[kind](self, want, got)
