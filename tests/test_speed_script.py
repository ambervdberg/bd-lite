"""Exercise the benchmark without a native beads installation."""

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import Mock

import pytest
from speed_data import synthetic_export

from bd_lite.proc import NO_WINDOW

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("speed", ROOT / "scripts" / "speed.py")
speed = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(speed)


@pytest.fixture
def fake_bd(tmp_path):
    script = tmp_path / "fake_bd.py"
    log = tmp_path / "calls.jsonl"
    script.write_text('''import json
import os
import sys
from pathlib import Path
from unittest.mock import Mock

log = Path(sys.argv[1])
args = sys.argv[2:]
readonly_off = args[:1] == ["--readonly=false"]
if readonly_off:
    args = args[1:]
assert not any(key.upper().startswith(("BEADS_", "BD_")) for key in os.environ)
repo = Path.cwd()
entry = {"args": args, "repo": str(repo), "seen": (repo / "seen").exists(), "readonly_off": readonly_off}
with log.open("a", encoding="utf-8") as out:
    out.write(json.dumps(entry) + "\\n")
if args == ["version"]:
    print(os.environ.get("SPEED_VERSION", "bd version 1.3.1"))
elif args == ["init", "--non-interactive", "-p", "gx"]:
    (repo / ".beads").mkdir()
elif args[0] == "import":
    if not readonly_off:
        print("Error: import failed: import chunk 1/1 failed: embeddeddolt: store is read-only", file=sys.stderr)
        sys.exit(1)
    assert (repo / ".beads").is_dir()
    (repo / "data.jsonl").write_bytes(Path(args[1]).read_bytes())
elif args == ["dolt", "stop"]:
    sys.exit(1)
elif args in (["list", "--json", "--limit", "100000"], ["ready", "--json", "--limit", "100000"]):
    (repo / "seen").touch()
    if os.environ.get("SPEED_FAIL"):
        print("fake query failed", file=sys.stderr)
        sys.exit(2)
    records = [json.loads(line) for line in (repo / "data.jsonl").read_text().splitlines()]
    print(json.dumps(records if args[0] == "list" else records[:1]))
else:
    raise AssertionError(args)
''', encoding="utf-8")
    return [sys.executable, str(script), str(log)], log


def calls(log):
    return [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]


def test_lite_end_to_end(tmp_path):
    config = tmp_path / "original-config"
    config.mkdir()
    config_file = config / "config.json"
    config_file.write_text('{"real_bd": ""}', encoding="utf-8")
    storage = tmp_path / "original-server"
    env = dict(os.environ, BD_LITE_CONFIG_HOME=str(config), BD_LITE_HOME=str(storage), BEADS_DIR="must-not-be-used")
    result = subprocess.run([sys.executable, str(ROOT / "scripts" / "speed.py"), "--beads", "4", "--cold", "1", "--warm", "1"],
                            cwd=ROOT, env=env, capture_output=True, timeout=40, creationflags=NO_WINDOW)
    assert result.returncode == 0, result.stderr.decode("utf-8", "replace")
    output = result.stdout.decode("utf-8")
    rows = [line for line in output.splitlines() if line.startswith("| bd-lite |")]
    assert len(rows) == 4
    for command in speed.COMMANDS:
        for state in ("cold", "warm"):
            line = next(line for line in rows if f"{command} | {state}" in line)
            fields = [field.strip() for field in line.split("|")[1:-1]]
            assert 0 < float(fields[4]) <= float(fields[3]) <= float(fields[5])
            assert len(fields) == 6
    assert "beads: not measured (no native bd configured)" in output
    assert "Samples: 1 cold, 1 warm" in output
    assert "OS disk cache is not flushed" in output
    assert "untimed warmup" in output
    assert f"Both tools ran both commands with --limit {speed.LIMIT}." in output
    assert "Issues imported: 4" in output
    assert "| Tool | Command | State | Median ms | Min ms | Max ms |" in output.splitlines()
    assert "bd-lite returned 3 issues for `list` and 1 for `ready`." in output.splitlines()
    assert "Both tools returned" not in output
    assert str(tmp_path) not in output
    assert "8790" not in output
    assert "bd-lite: list" in result.stderr.decode("utf-8")
    assert config_file.read_text(encoding="utf-8") == '{"real_bd": ""}'
    assert list(config.iterdir()) == [config_file]
    assert not storage.exists()


def test_refuses_bd_lite(fake_bd, monkeypatch, tmp_path):
    bd, _ = fake_bd
    monkeypatch.setenv("SPEED_VERSION", "bd (bd-lite 0.1.24)")
    with pytest.raises(RuntimeError, match="native bd reports bd-lite"):
        speed.native_version(bd, tmp_path, speed.clean_env())


def test_beads_flow(fake_bd, monkeypatch, tmp_path):
    bd, log = fake_bd
    monkeypatch.setenv("BD_LITE_HOME", "do-not-use")
    monkeypatch.setenv("BD_DATABASE", "do-not-use")
    monkeypatch.setenv("BEADS_DIR", "do-not-use")
    export = tmp_path / "issues.jsonl"
    export.write_text("\n".join(synthetic_export(4)) + "\n", encoding="utf-8")
    assert speed.native_version(bd, tmp_path, speed.clean_env()) == "1.3.1"
    rows, counts = speed.measure_beads(bd, tmp_path, export, 2, 2)
    assert counts == {"list": {4}, "ready": {1}}
    assert len(rows) == 4
    for command in speed.COMMANDS:
        for state in ("cold", "warm"):
            assert any(f"{command} | {state}" in line for line in rows)
    entries = calls(log)
    assert all(entry["readonly_off"] for entry in entries[1:])
    assert entries[1]["args"] == ["init", "--non-interactive", "-p", "gx"]
    assert entries[2]["args"] == ["import", str(export)]
    assert entries[3]["args"] == ["dolt", "stop"]
    queries = [entry for entry in entries if entry["args"][0] in speed.COMMANDS]
    assert len(queries) == 10
    for command in speed.COMMANDS:
        group = [entry for entry in queries if entry["args"][0] == command]
        assert all(entry["args"] == [command, "--json", "--limit", "100000"] for entry in group)
        assert [entry["seen"] for entry in group] == [False, False, False, True, True]
        assert len({entry["repo"] for entry in group}) == 3
        assert all(any(stop["repo"] == entry["repo"] and stop["args"] == ["dolt", "stop"] for stop in entries)
                   for entry in group)
    assert export.read_bytes() == (tmp_path / "beads" / "data.jsonl").read_bytes()


def test_beads_failure_stops_dolt(fake_bd, monkeypatch, tmp_path):
    bd, log = fake_bd
    monkeypatch.setenv("SPEED_FAIL", "1")
    export = tmp_path / "issues.jsonl"
    export.write_text("\n".join(synthetic_export(1)), encoding="utf-8")
    with pytest.raises(RuntimeError, match="fake query failed") as caught:
        speed.measure_beads(bd, tmp_path, export, 1, 1)
    assert "--json" in str(caught.value)
    entries = calls(log)
    assert entries[-2]["args"] == ["dolt", "stop"]
    assert entries[-2]["repo"].endswith("beads-list-0")
    assert entries[-1]["args"] == ["dolt", "stop"]


def test_explicit_missing_bd_is_error(tmp_path, capsys):
    assert speed.main(["--bd", str(tmp_path / "missing-bd")]) == 1
    assert "failed" in capsys.readouterr().err


def test_main_keeps_lite_rows_when_beads_fails(tmp_path, monkeypatch, capsys):
    bd = tmp_path / "bd"
    bd.touch()
    rows = [f"| bd-lite | list | {state} | 1.00 | 1.00 | 1.00 |" for state in ("cold", "warm")]
    monkeypatch.setattr(speed, "native_version", Mock(return_value="bd version 1.3.1"))
    monkeypatch.setattr(speed, "measure_beads", Mock(side_effect=RuntimeError("bd import failed (1):\nembeddeddolt: store is read-only")))
    monkeypatch.setattr(speed, "measure_lite", Mock(return_value=(rows, {"list": {3}, "ready": {1}})))

    assert speed.main(["--bd", str(bd)]) == 1
    output = capsys.readouterr().out
    assert all(row in output for row in rows)
    assert "bd-lite returned 3 issues for `list` and 1 for `ready`." in output.splitlines()
    assert "Both tools returned" not in output
    assert [line for line in output.splitlines() if "Beads failed:" in line] == [
        "- Beads failed: bd import failed (1): embeddeddolt: store is read-only"
    ]


def test_main_reports_lite_failure_after_beads_failure(tmp_path, monkeypatch, capsys):
    bd = tmp_path / "bd"
    bd.touch()
    monkeypatch.setattr(speed, "native_version", Mock(return_value="bd version 1.3.1"))
    monkeypatch.setattr(speed, "measure_beads", Mock(side_effect=RuntimeError("bd import failed (1):\nembeddeddolt: store is read-only")))
    monkeypatch.setattr(speed, "measure_lite", Mock(side_effect=RuntimeError("bd-lite failed")))

    assert speed.main(["--bd", str(bd)]) == 1
    assert capsys.readouterr().err.startswith("speed:")


def test_server_stops_after_error(tmp_path, monkeypatch):
    process = Mock()
    process.poll.return_value = None
    opener = Mock()
    opener.open.return_value.__enter__ = Mock(return_value=Mock(status=200))
    opener.open.return_value.__exit__ = Mock(return_value=False)
    monkeypatch.setattr(speed.subprocess, "Popen", Mock(return_value=process))
    monkeypatch.setattr(speed.urllib.request, "build_opener", Mock(return_value=opener))
    with pytest.raises(RuntimeError, match="query failed"):
        with speed.server(tmp_path, {"BD_LITE_HOME": str(tmp_path)}, 12345):
            raise RuntimeError("query failed")
    process.terminate.assert_called_once_with()
    process.wait.assert_called_once_with(timeout=5)


@pytest.mark.parametrize("system, expected", [("Windows", "Windows"), ("Linux", "Linux"), ("Darwin", "macOS")])
def test_report_omits_machine_details(fake_bd, monkeypatch, tmp_path, capsys, system, expected):
    bd, _ = fake_bd
    monkeypatch.setenv("SPEED_VERSION", "bd version 1.3.1 (c1c4b642a: HEAD@c1c4b642ac1c)")
    monkeypatch.setattr(speed.platform, "system", lambda: system)
    monkeypatch.setattr(speed.platform, "release", lambda: "7.0.0-48-generic")
    monkeypatch.setattr(speed.platform, "machine", lambda: "x86_64")
    monkeypatch.setattr(speed.platform, "processor", lambda: "private-cpu")
    version = speed.native_version(bd, tmp_path, speed.clean_env())
    monkeypatch.setattr(speed, "native_version", Mock(return_value=version))
    monkeypatch.setattr(speed, "measure_beads", Mock(return_value=([], {"list": {3}, "ready": {1}})))
    monkeypatch.setattr(speed, "measure_lite", Mock(return_value=([], {"list": {3}, "ready": {1}})))

    assert speed.main(["--bd", str(tmp_path / "bd")]) == 0
    output = capsys.readouterr().out
    assert f"- OS: {expected}\n" in output
    assert "- beads: 1.3.1\n" in output
    assert len(speed.machine_details()) == 4
    for detail in ("CPU", "CPU count", "RAM", "7.0.0-48-generic", "x86_64", "private-cpu", "c1c4b642a", "HEAD@"):
        assert detail not in output


def test_refuses_empty_version(fake_bd, monkeypatch, tmp_path):
    bd, _ = fake_bd
    monkeypatch.setenv("SPEED_VERSION", "")
    with pytest.raises(RuntimeError, match="native bd returned an empty version"):
        speed.native_version(bd, tmp_path, speed.clean_env())


@pytest.mark.parametrize("beads_counts, expected", [
    ({"list": {377}, "ready": {63}}, [
        "Both tools returned the same rows in this run: 377 issues for `list` and 63 for `ready`."
    ]),
    ({"list": {378, 377}, "ready": {64}}, [
        "beads returned 377, 378 issues for `list` and 64 for `ready`.",
        "bd-lite returned 377 issues for `list` and 63 for `ready`."
    ]),
])
def test_main_reports_row_counts(monkeypatch, capsys, beads_counts, expected):
    monkeypatch.setattr(speed, "native_version", Mock(return_value="1.3.1"))
    monkeypatch.setattr(speed, "measure_beads", Mock(return_value=([], beads_counts)))
    monkeypatch.setattr(speed, "measure_lite", Mock(return_value=([], {"list": {377}, "ready": {63}})))

    assert speed.main(["--bd", "native-bd"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert [line for line in lines if "returned" in line] == expected
    header = "| Tool | Command | State | Median ms | Min ms | Max ms |"
    assert header in lines
    assert lines.index(expected[-1]) < lines.index(header)
    assert lines[lines.index(header) + 1] == "| --- | --- | --- | ---: | ---: | ---: |"


def test_row_has_plain_names_and_six_columns():
    assert speed.row("bd-lite", "list", "cold", [(1.0, 3), (3.0, 4)]) == (
        "| bd-lite | list | cold | 2.00 | 1.00 | 3.00 |"
    )
