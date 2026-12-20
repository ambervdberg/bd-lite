"""The normal install upgrade steps with a fake runner, so no server, uv or setup really runs."""

import json
import subprocess
from pathlib import Path

import pytest

from bd_lite.admin import upgrade_steps

ENTRIES = {"bd": "/bin/bd", "bd-lite": "/bin/bd-lite", "bd-lite-server": "/bin/bd-lite-server"}
PLAN = {"entries": ENTRIES, "requirement": "bd-lite[azure] @ git+https://example.test/bd-lite",
        "version": "0.8.0", "old": "0.7.1", "tool_folder": "/tools/bd-lite"}
STEPS = {"stop": ["/bin/bd-lite", "stop"], "upgrade": ["uv", "tool", "upgrade", "bd-lite"],
         "setup": ["/bin/bd-lite", "setup", "--yes"], "version": ["/bin/bd", "version"]}
REINSTALL = "uv tool install --reinstall 'bd-lite[azure] @ git+https://example.test/bd-lite', then bd-lite setup --yes"


class FakeRun:
    def __init__(self, fail=None, version="bd-lite 0.8.0\n"):
        self.calls, self.fail, self.version = [], fail, version

    def __call__(self, args):
        self.calls.append(args)
        if self.fail == args:
            return subprocess.CompletedProcess(args, 1, "", "it broke\n")
        if self.fail == ["raise", *args]:
            raise FileNotFoundError("no such program")
        return subprocess.CompletedProcess(args, 0, self.version if args == STEPS["version"] else "", "")


def steps(run, wait=None):
    lines = []
    code = upgrade_steps.run_steps(PLAN, run=run, wait=wait, out=lines.append)
    return code, "\n".join(lines)


def test_success_runs_steps_in_order_and_reports_version():
    run = FakeRun()
    code, text = steps(run, wait=lambda: [])
    assert code == 0
    assert run.calls == list(STEPS.values())
    assert "Upgraded bd-lite 0.7.1 to 0.8.0" in text


@pytest.mark.parametrize("name, repair", [
    ("stop", "nothing changed. Run bd-lite start if the tracker is down, then bd-lite upgrade again"),
    ("upgrade", REINSTALL),
    ("setup", "bd-lite setup --yes"),
    ("version", REINSTALL),
])
def test_failed_step_is_named_with_repair_and_stops(name, repair):
    run = FakeRun(fail=STEPS[name])
    code, text = steps(run)
    assert code == 1
    assert f"Step {name} failed: it broke\nRepair: {repair}" in text
    expected = list(STEPS.values())[:list(STEPS).index(name) + 1]
    assert run.calls == expected + ([[ENTRIES["bd-lite"], "start"]] if name != "stop" else [])


def test_missing_program_counts_as_failed_step():
    code, text = steps(FakeRun(fail=["raise", *STEPS["upgrade"]]))
    assert code == 1
    assert "Step upgrade failed: no such program" in text


def test_wrong_version_after_upgrade_fails():
    run = FakeRun(version="bd-lite 0.7.1\n")
    code, text = steps(run)
    assert code == 1
    assert "Step version failed: expected 0.8.0, got 'bd-lite 0.7.1'" in text
    assert f"Repair: {REINSTALL}" in text
    assert run.calls[-1] == [ENTRIES["bd-lite"], "start"]


def test_held_files_stop_before_uv_runs():
    run = FakeRun()
    code, text = steps(run, wait=lambda: ["/tools/bd-lite/Scripts/python.exe"])
    assert code == 1
    assert "Step wait failed" in text and "/tools/bd-lite/Scripts/python.exe" in text
    assert "Repair: close the programs that run bd or bd-lite" in text
    assert run.calls == [STEPS["stop"], [ENTRIES["bd-lite"], "start"]]


def test_failed_recovery_start_keeps_original_failure():
    run = FakeRun(fail=STEPS["upgrade"])

    def fail_start(args):
        if args == [ENTRIES["bd-lite"], "start"]:
            run.calls.append(args)
            raise OSError("start broke")
        return run(args)

    code, text = steps(fail_start)
    assert code == 1
    assert "Step upgrade failed: it broke" in text
    assert text.count("Step start failed: start broke\nRepair: bd-lite start") == 1
    assert run.calls == [STEPS["stop"], STEPS["upgrade"], [ENTRIES["bd-lite"], "start"]]


def held_opener(held):
    def opener(path, mode):
        assert mode == "r+b"
        if str(path) in held:
            raise PermissionError(13, "in use")
        if str(path).endswith("gone.exe"):
            raise FileNotFoundError(path)
        return open(path, "rb")
    return opener


def test_files_in_use_lists_held_and_skips_missing(tmp_path):
    free, held = tmp_path / "free.exe", tmp_path / "held.dll"
    free.write_bytes(b"x")
    held.write_bytes(b"x")
    assert upgrade_steps.files_in_use([free, held, tmp_path / "gone.exe"], held_opener({str(held)})) == [str(held)]


def test_wait_free_waits_until_released_or_gives_up(tmp_path):
    path = tmp_path / "python.exe"
    path.write_bytes(b"x")
    held = {str(path)}
    sleeps = []

    def sleep(seconds):
        sleeps.append(seconds)
        if len(sleeps) == 3:
            held.clear()

    assert upgrade_steps.wait_free([path], sleep=sleep, opener=held_opener(held)) == []
    assert len(sleeps) == 3
    held.add(str(path))
    assert upgrade_steps.wait_free([path], sleep=lambda s: None, seconds=5, opener=held_opener(held)) == [str(path)]


def test_locked_files_are_programs_and_libraries_plus_entry_points(tmp_path):
    for name in ("Scripts/python.exe", "Lib/site-packages/x/_speed.pyd", "Scripts/vcruntime.DLL",
                 "Lib/site-packages/x/__init__.py"):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_bytes(b"x")
    found = upgrade_steps.locked_files(tmp_path, {"bd": "C:/bin/bd.exe"})
    assert sorted(str(path.relative_to(tmp_path)).replace("\\", "/") for path in found[:-1]) == [
        "Lib/site-packages/x/_speed.pyd", "Scripts/python.exe", "Scripts/vcruntime.DLL"]
    assert found[-1] == Path("C:/bin/bd.exe")


@pytest.mark.parametrize("custom_log", [False, True])
def test_main_reads_plan_logs_and_pauses(tmp_path, monkeypatch, custom_log):
    plan_file = tmp_path / "plan.json"
    plan = {**PLAN, "tool_folder": str(tmp_path / "tool")}
    log_path = tmp_path / ("board-upgrade.log" if custom_log else "upgrade.log")
    if custom_log:
        plan["log"] = str(log_path)
    log_path.write_text("earlier output\n", encoding="utf-8")
    plan_file.write_text(json.dumps(plan), encoding="utf-8")
    run = FakeRun()
    monkeypatch.setattr(upgrade_steps, "_run", run)
    monkeypatch.setattr(upgrade_steps, "files_in_use", lambda paths, opener=open: [])
    pauses = []
    assert upgrade_steps.main([str(plan_file)], pause=pauses.append) == 0
    assert pauses == ["Press Enter to close this window."]
    log = log_path.read_text(encoding="utf-8")
    assert log.startswith("earlier output\n")
    assert f"Log: {log_path}" in log
    assert "stop: /bin/bd-lite stop" in log and "Upgraded bd-lite 0.7.1 to 0.8.0" in log
    assert run.calls == list(STEPS.values())


def test_unknown_version_reports_what_bd_version_says():
    lines = []
    run = FakeRun(version="bd (bd-lite 0.7.99)\n")
    assert upgrade_steps.run_steps({**PLAN, "version": ""}, run=run, out=lines.append) == 0
    assert lines[-1] == "Upgraded bd-lite 0.7.1 to bd (bd-lite 0.7.99)"
