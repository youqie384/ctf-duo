import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parents[1]
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import coop_state as cs  # noqa: E402


def _new_run(tmp_path: Path) -> Path:
    run = cs.ensure_run_dir(tmp_path / "run")
    cs.write_mission(
        run,
        {
            "run_id": "unit",
            "target": "http://127.0.0.1:18091/",
            "goal": "read the flag",
            "task": "unit test",
            "scope": "web",
        },
    )
    return run


def test_idea_lifecycle_and_priority(tmp_path):
    run = _new_run(tmp_path)
    low = cs.add_idea(run, title="low", hypothesis="low priority", priority=5, round_num=1)
    high = cs.add_idea(run, title="high", hypothesis="high priority", priority=1, round_num=1)
    duplicate = cs.add_idea(run, title="high", hypothesis="high priority", priority=1)

    assert duplicate["_duplicate"] is True
    claim = cs.claim_next_idea(run)
    assert claim["done"] is False
    assert claim["idea"]["id"] == high["id"]
    assert claim["idea"]["status"] == "in_progress"
    assert claim["counts"]["in_progress"] == 1

    updated = cs.update_idea(
        run,
        idea_id=high["id"],
        status="confirmed",
        result_summary="evidence matched",
        evidence_paths=["/tmp/evidence.txt"],
        confidence=0.9,
    )
    assert updated["counts"]["confirmed"] == 1
    assert updated["idea"]["confidence"] == 0.9

    finding = cs.record_finding(
        run,
        title="command injection",
        severity="high",
        vuln_type="command_injection",
        evidence="FLAG{unit}",
        verified=True,
        endpoint="http://127.0.0.1:18091/calc",
        reproduction_steps=["GET /calc?num=1;cat /flag"],
        idea_id=high["id"],
        evidence_paths=["/tmp/evidence.txt"],
    )
    assert finding["finding"]["status"] == "verified"
    assert finding["total"] == 1

    progress = cs.progress_summary(run)
    assert progress["ideas"]["total"] == 2
    assert progress["findings"]["verified"] == 1
    assert progress["ideas"]["pending"][0]["id"] == low["id"]

    finish = cs.finish_executor(run, "unit done")
    assert finish["finished"] is True
    assert cs.claim_next_idea(run)["done"] is True


def test_pointer_and_env_resolution(tmp_path, monkeypatch):
    run = _new_run(tmp_path)
    pointer = tmp_path / "pointer.json"
    cs.write_pointer(run, run_id="unit", pointer_path=pointer)

    monkeypatch.delenv("VULNCLAW_COOP_DIR", raising=False)
    monkeypatch.setenv("VULNCLAW_COOP_POINTER", str(pointer))
    assert cs.resolve_run_dir(require_mission=True) == run.resolve()

    other = _new_run(tmp_path / "other")
    monkeypatch.setenv("VULNCLAW_COOP_DIR", str(other))
    assert cs.resolve_run_dir(require_mission=True) == other.resolve()


def test_catalog_search():
    result = cs.search_catalog("sql injection")
    assert result["matches"], "sqlmap should match"
    assert result["matches"][0]["id"] == "sqlmap"

    result = cs.search_catalog("nmap")
    assert any(item["id"] == "nmap" for item in result["matches"])

    summary = cs.search_catalog("")
    assert "categories" in summary
    assert summary["entry_count"] > 10


def test_contract_contains_control_plane(tmp_path):
    run = _new_run(tmp_path)
    text = cs.coop_contract(run)
    assert "Cooperative executor mode" in text
    assert "coop_next_idea" in text
    assert str(run.resolve()) in text


def test_record_finding_upgrades_candidate_to_verified(tmp_path):
    run = _new_run(tmp_path)
    endpoint = "http://127.0.0.1:18091/calc"
    cs.record_finding(run, title="cmd inj", endpoint=endpoint, evidence="baseline diff", verified=False)
    result = cs.record_finding(
        run,
        title="cmd inj",
        endpoint=endpoint,
        evidence="FLAG{upgrade}",
        verified=True,
        reproduction_steps=["GET /calc?num=1;cat /flag"],
        evidence_paths=["/tmp/e.txt"],
    )
    assert result.get("upgraded") is True
    findings = cs.list_findings(run)
    assert len(findings) == 1
    assert findings[0]["verified"] is True
    assert findings[0]["status"] == "verified"
    assert "FLAG{upgrade}" in findings[0]["evidence"]
    assert findings[0]["reproduction_steps"] == ["GET /calc?num=1;cat /flag"]
    again = cs.record_finding(run, title="cmd inj", endpoint=endpoint, verified=True)
    assert again.get("_duplicate") is True
    assert len(cs.list_findings(run)) == 1


def test_terminal_run_refuses_executor_writes(tmp_path):
    run = _new_run(tmp_path)
    cs.add_idea(run, title="t", hypothesis="h")
    cs.write_json(run / "state.json", {"status": "goal_achieved"})
    with pytest.raises(cs.CoopStateError):
        cs.claim_next_idea(run)
    with pytest.raises(cs.CoopStateError):
        cs.record_finding(run, title="x", verified=True)
    with pytest.raises(cs.CoopStateError):
        cs.add_idea(run, title="y")
    with pytest.raises(cs.CoopStateError):
        cs.append_observation(run, summary="note")
    with pytest.raises(cs.CoopStateError):
        cs.finish_executor(run)
    assert cs.progress_summary(run)["ideas"]["total"] == 1
    assert cs.mission_summary(run)["run_status"] == "goal_achieved"


def test_corrupt_json_preserved_as_backup(tmp_path):
    run = _new_run(tmp_path)
    (run / "ideas.json").write_text("{corrupt", encoding="utf-8")
    assert cs.list_ideas(run) == []
    backups = list(run.glob("ideas.json.corrupt-*"))
    assert len(backups) == 1
    assert backups[0].read_text(encoding="utf-8") == "{corrupt"


def test_clamp_idea_target():
    mission = "http://127.0.0.1:18091/"
    assert cs.clamp_idea_target("", mission) == (mission, False)
    assert cs.clamp_idea_target("http://127.0.0.1:18091/calc", mission) == (
        "http://127.0.0.1:18091/calc",
        False,
    )
    assert cs.clamp_idea_target("http://10.0.0.9/", mission) == (mission, True)
    assert cs.clamp_idea_target("10.0.0.9:8080", "127.0.0.1") == ("127.0.0.1", True)
    # 同主机不同端口按 host 级口径放行（范围由 mission scope 与约束策略兜底）
    assert cs.clamp_idea_target("http://127.0.0.1:9999/", mission)[1] is False


def _dead_pid() -> int:
    proc = subprocess.Popen([sys.executable, "-c", "pass"])
    proc.wait()
    return proc.pid


def test_pointer_takeover_guard(tmp_path):
    runs = tmp_path / "runs"
    a = cs.ensure_run_dir(runs / "a")
    b = cs.ensure_run_dir(runs / "b")
    pointer = runs / ".coop_active.json"
    cs.write_json(a / "state.json", {"status": "running"})
    cs.write_pointer(a, run_id="a", pointer_path=pointer, pid=os.getpid(), status="running")
    ok, reason = cs.check_pointer_takeover(pointer, b)
    assert ok is False and "still running" in reason
    ok, reason = cs.check_pointer_takeover(pointer, b, force=True)
    assert ok is True and reason.startswith("forced takeover")
    assert cs.check_pointer_takeover(pointer, a)[0] is True  # 同名 resume 不拦
    cs.write_pointer(a, run_id="a", pointer_path=pointer, pid=_dead_pid(), status="running")
    assert cs.check_pointer_takeover(pointer, b)[0] is True  # pid 已死 → 陈旧指针
    cs.write_json(a / "state.json", {"status": "goal_achieved"})
    cs.write_pointer(a, run_id="a", pointer_path=pointer, pid=os.getpid(), status="running")
    assert cs.check_pointer_takeover(pointer, b)[0] is True  # 前 run 终态


def test_clear_pointer_if_owner(tmp_path):
    runs = tmp_path / "runs"
    a = cs.ensure_run_dir(runs / "a")
    b = cs.ensure_run_dir(runs / "b")
    pointer = runs / ".coop_active.json"
    cs.write_pointer(a, run_id="a", pointer_path=pointer)
    assert cs.clear_pointer_if_owner(pointer, b) is False
    assert cs.clear_pointer_if_owner(pointer, a) is True
    data = cs.read_json(pointer, {})
    assert data.get("run_dir") is None
    assert cs.clear_pointer_if_owner(pointer, a) is False  # 幂等
