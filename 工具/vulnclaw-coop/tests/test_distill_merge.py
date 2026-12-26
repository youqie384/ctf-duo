"""Unit tests: coop verified findings -> distiller-compatible evidence dicts.

Run with the system interpreter::

    python3 -m pytest -q 工具/vulnclaw-coop/tests/test_distill_merge.py
"""

import json
import sys
from pathlib import Path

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


def _run_with_findings(tmp_path: Path) -> Path:
    run = _new_run(tmp_path)
    cs.record_finding(
        run,
        title="verified rce",
        severity="critical",
        vuln_type="RCE",
        evidence="flag{x} via /hack",
        verified=True,
        endpoint="http://t/hack",
        reproduction_steps=["step1", "step2"],
    )
    cs.record_finding(run, title="unverified candidate", severity="high", evidence="maybe")
    return run


def _clear_env(monkeypatch):
    monkeypatch.delenv("VULNCLAW_COOP_DIR", raising=False)
    monkeypatch.delenv("VULNCLAW_COOP_POINTER", raising=False)


def test_maps_only_verified(tmp_path):
    run = _run_with_findings(tmp_path)
    out = cs.verified_findings_for_distillation(run_dir=run)
    assert len(out) == 1
    finding = out[0]
    assert finding["finding_id"] == "finding-001"
    assert finding["verified"] is True
    assert finding["status"] == "verified"
    assert finding["title"] == "verified rce"
    assert finding["endpoint"] == "http://t/hack"
    assert finding["source"] == "coop"
    assert "flag" in finding["evidence"]
    assert finding["reproduction_steps"] == ["step1", "step2"]


def test_bounds_evidence(tmp_path):
    run = _new_run(tmp_path)
    cs.record_finding(run, title="big", verified=True, evidence="x" * 20000)
    out = cs.verified_findings_for_distillation(run_dir=run)
    assert len(out[0]["evidence"]) <= cs.DISTILL_EVIDENCE_LIMIT


def test_bounds_endpoint_and_vuln_type(tmp_path):
    run = _new_run(tmp_path)
    doc = {
        "version": 1,
        "findings": [
            {
                "id": "finding-001",
                "title": "big",
                "verified": True,
                "endpoint": "E" * 200000,
                "vuln_type": "V" * 200000,
            }
        ],
    }
    (run / "findings.json").write_text(json.dumps(doc), encoding="utf-8")
    out = cs.verified_findings_for_distillation(run_dir=run)
    assert len(out[0]["endpoint"]) <= cs.DISTILL_ENDPOINT_LIMIT
    assert len(out[0]["vuln_type"]) <= cs.DISTILL_VULN_TYPE_LIMIT


def test_malformed_steps_never_raise(tmp_path):
    run = _new_run(tmp_path)
    for bad in (5, "step one", {"a": 1}):
        doc = {
            "version": 1,
            "findings": [
                {"id": "finding-001", "title": "t", "verified": True, "reproduction_steps": bad}
            ],
        }
        (run / "findings.json").write_text(json.dumps(doc), encoding="utf-8")
        out = cs.verified_findings_for_distillation(run_dir=run)
        assert out[0]["reproduction_steps"] == []


def test_env_resolution(tmp_path, monkeypatch):
    run = _run_with_findings(tmp_path)
    _clear_env(monkeypatch)
    monkeypatch.setenv("VULNCLAW_COOP_DIR", str(run))
    out = cs.verified_findings_for_distillation()
    assert len(out) == 1
    assert out[0]["finding_id"] == "finding-001"


def test_run_name_derivation(tmp_path, monkeypatch):
    workspace = tmp_path / "ws"
    coop = workspace / "vulnclaw-output" / "coop-x"
    coop.mkdir(parents=True)
    cs.record_finding(coop, title="derived", verified=True, evidence="e")
    monkeypatch.setattr(cs, "WORKSPACE_ROOT", workspace)
    _clear_env(monkeypatch)
    out = cs.verified_findings_for_distillation(run_name="coop-x-r01")
    assert len(out) == 1
    assert out[0]["title"] == "derived"
    assert cs.coop_dir_for_run("plain-run") is None
    assert cs.coop_dir_for_run("coop-missing-r01") is None


def test_no_pointer_fallback(tmp_path, monkeypatch):
    run = _run_with_findings(tmp_path)
    pointer = tmp_path / "pointer.json"
    cs.write_pointer(run, pointer_path=pointer)
    monkeypatch.setattr(cs, "DEFAULT_POINTER", pointer)
    _clear_env(monkeypatch)
    assert cs.verified_findings_for_distillation() == []
    assert cs.verified_findings_for_distillation(run_name="unrelated-run") == []


def test_no_run_returns_empty(tmp_path, monkeypatch):
    monkeypatch.setattr(cs, "DEFAULT_POINTER", tmp_path / "absent.json")
    _clear_env(monkeypatch)
    assert cs.verified_findings_for_distillation() == []


def test_corrupt_findings_returns_empty(tmp_path):
    run = _new_run(tmp_path)
    (run / "findings.json").write_text("{not json", encoding="utf-8")
    assert cs.verified_findings_for_distillation(run_dir=run) == []


def test_provenance_fields(tmp_path):
    run = _run_with_findings(tmp_path)
    out = cs.verified_findings_for_distillation(run_dir=run)
    assert out[0]["coop_run_dir"] == str(run)
    assert out[0]["path"].endswith("findings.json")


def test_mark_and_skip_distilled(tmp_path):
    run = _run_with_findings(tmp_path)
    out = cs.verified_findings_for_distillation(run_dir=run)
    cs.mark_findings_distilled("unit-r01", out, ["lesson-a"], run_dir=run)
    assert cs.verified_findings_for_distillation(run_dir=run) == []
    again = cs.verified_findings_for_distillation(run_dir=run, skip_distilled=False)
    assert len(again) == 1
    marker = json.loads((run / "distilled_findings.json").read_text(encoding="utf-8"))
    entry = marker["finding-001"]
    assert entry["lesson_ids"] == ["lesson-a"]
    assert entry["run_id"] == "unit-r01"
    assert entry["coop_dir"] == str(run)


def test_mark_never_raises(tmp_path, monkeypatch):
    _clear_env(monkeypatch)
    cs.mark_findings_distilled("no-such-run-r01", [{"finding_id": "x", "source": "coop"}])


def test_failed_paths_from_refuted_ideas(tmp_path):
    run = _new_run(tmp_path)
    cs.add_idea(run, title="dead end sqli", hypothesis="no injection point", round_num=1)
    cs.add_idea(run, title="blocked upload", hypothesis="needs auth", round_num=1)
    cs.add_idea(run, title="live idea", hypothesis="still open", round_num=1)
    ideas = cs.list_ideas(run)
    cs.update_idea(run, idea_id=ideas[0]["id"], status="refuted", result_summary="no injection point found")
    cs.update_idea(run, idea_id=ideas[1]["id"], status="blocked")
    paths = cs.coop_failed_paths(run_dir=run)
    assert len(paths) == 2
    assert all(p["status"] == "failed" and p["source"] == "coop" for p in paths)
    names = " ".join(p["name"] for p in paths)
    assert "dead end sqli" in names and "blocked upload" in names
    assert "live idea" not in names