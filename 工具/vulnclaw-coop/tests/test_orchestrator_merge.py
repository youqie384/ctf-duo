#!/usr/bin/env python3
"""Integration: coop-merge v2 in both distillation entry points.

Covers the run-completion scheduler (orchestrator) and the manual backfill
(``vulnclaw learn`` -> experience_ops.distill_run): run-bound resolution,
content-key dedup against realistic built-in finding ids, and stale-pointer
isolation.

Run with the VulnClaw virtualenv interpreter::

    ~/.local/venvs/vulnclaw/bin/python 工具/vulnclaw-coop/tests/test_orchestrator_merge.py
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))

import coop_state as cs  # noqa: E402


class _FakeFinding:
    """Session finding stub: attribute access + model_dump like the real model."""

    def __init__(self, **kw):
        self.__dict__.update(kw)

    def model_dump(self, mode="json"):
        return dict(self.__dict__)


def _coop_run(tmp: Path, name: str = "coop-run") -> Path:
    run = cs.ensure_run_dir(tmp / name)
    cs.write_mission(
        run,
        {
            "run_id": "merge-test",
            "target": "http://127.0.0.1:18091/",
            "goal": "read the flag",
            "task": "merge test",
            "scope": "web",
        },
    )
    cs.record_finding(
        run,
        title="coop verified rce",
        severity="critical",
        evidence="flag{x} via /hack",
        verified=True,
        endpoint="http://t/hack",
    )
    return run


def _scheduler_merge(session_findings: list, tmp: Path, *, run_name: str, env_dir: Path | None):
    """Drive the patched completion scheduler with stubs; return merged findings."""
    import vulnclaw.agent.distiller as distiller
    import vulnclaw.config.token_provider as tp
    import vulnclaw.orchestrator as orch

    saved_env = os.environ.get("VULNCLAW_COOP_DIR")
    os.environ.pop("VULNCLAW_COOP_DIR", None)
    os.environ.pop("VULNCLAW_COOP_POINTER", None)
    if env_dir is not None:
        os.environ["VULNCLAW_COOP_DIR"] = str(env_dir)

    captured: dict = {}

    def fake_schedule(*, artifacts, llm, store, run_context, merge_threshold=None):
        captured["artifacts"] = artifacts
        thread = threading.Thread(target=lambda: None)
        thread.start()
        return thread

    originals = (
        tp.has_llm_credentials,
        distiller.configured_distiller,
        distiller.schedule_run_distillation,
    )
    tp.has_llm_credentials = lambda cfg: True
    distiller.configured_distiller = lambda cfg: object()
    distiller.schedule_run_distillation = fake_schedule
    events: list = []
    try:
        agent = SimpleNamespace(
            config=SimpleNamespace(llm=object()),
            session_state=SimpleNamespace(
                findings=session_findings,
                step_records=[],
                reasoning={},
                reflexion_snapshot={},
            ),
        )
        run_context = SimpleNamespace(
            run_name=run_name,
            run_dir=tmp,
            append_event=lambda kind, payload: events.append((kind, payload)),
        )
        target = SimpleNamespace(target_id="t1", raw="http://127.0.0.1:9/")
        orch._schedule_completed_run_distillation(agent, run_context, target)
    finally:
        (
            tp.has_llm_credentials,
            distiller.configured_distiller,
            distiller.schedule_run_distillation,
        ) = originals
        os.environ.pop("VULNCLAW_COOP_DIR", None)
        if saved_env is not None:
            os.environ["VULNCLAW_COOP_DIR"] = saved_env

    assert "artifacts" in captured, f"distillation was not scheduled: {events}"
    return captured["artifacts"]


def _learn_merge(tmp: Path, coop: Path):
    """Drive the patched ``learn`` path with stubs; return merged findings."""
    import vulnclaw.agent.context as context
    import vulnclaw.agent.distiller as distiller
    import vulnclaw.cli.experience_ops as ops
    import vulnclaw.config.token_provider as tp
    import vulnclaw.kb.experience as experience
    import vulnclaw.run_context as run_context_mod

    state_path = tmp / "state.json"
    tmp.mkdir(parents=True, exist_ok=True)
    state_path.write_text("{}", encoding="utf-8")
    run_context = SimpleNamespace(
        run_name="coop-learn-r01",
        run_dir=tmp,
        state_path=lambda: state_path,
        target_manifest=lambda: {"target_id": "t1"},
        append_event=lambda kind, payload: None,
    )
    session = SimpleNamespace(findings=[], step_records=[], reasoning={}, reflexion_snapshot={})
    captured: dict = {}

    def fake_persist(artifacts, llm, store, **kw):
        captured["artifacts"] = artifacts
        return []

    originals = (
        tp.has_llm_credentials,
        run_context_mod.load_run_context,
        context.SessionState.model_validate,
        distiller.configured_distiller,
        distiller.persist_distilled_lessons,
        experience.ExperienceStore,
        os.environ.get("VULNCLAW_COOP_DIR"),
    )
    os.environ["VULNCLAW_COOP_DIR"] = str(coop)
    tp.has_llm_credentials = lambda cfg: True
    run_context_mod.load_run_context = lambda *a, **kw: run_context
    context.SessionState.model_validate = staticmethod(lambda data: session)
    distiller.configured_distiller = lambda cfg: object()
    distiller.persist_distilled_lessons = fake_persist
    experience.ExperienceStore = lambda: None
    try:
        result = ops.distill_run(
            "coop-learn-r01", config=SimpleNamespace(llm=object()), runs_dir=str(tmp)
        )
    finally:
        (
            tp.has_llm_credentials,
            run_context_mod.load_run_context,
            context.SessionState.model_validate,
            distiller.configured_distiller,
            distiller.persist_distilled_lessons,
            experience.ExperienceStore,
            saved_env,
        ) = originals
        os.environ.pop("VULNCLAW_COOP_DIR", None)
        if saved_env is not None:
            os.environ["VULNCLAW_COOP_DIR"] = saved_env

    assert result.ok, f"learn path failed: {result.message}"
    assert "artifacts" in captured, "learn path did not reach persist"
    return list(captured["artifacts"].verified_findings)


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp_name:
        tmp = Path(tmp_name)

        coop = _coop_run(tmp / "case-env")
        artifacts = _scheduler_merge([], tmp / "case-env", run_name="merge-test-r01", env_dir=coop)
        merged = list(artifacts.verified_findings)
        ids = [str(f.get("finding_id") or f.get("id") or "") for f in merged]
        assert "finding-001" in ids, f"coop finding not merged: {ids}"
        assert merged[0].get("coop_run_dir") == str(coop)
        print("[1/7] completion scheduler: env-bound merge + provenance OK")

        artifacts = _scheduler_merge(
            [
                _FakeFinding(
                    verified=True,
                    id="RCE_http://t/hack",
                    title="coop verified rce",
                    endpoint="http://t/hack",
                )
            ],
            tmp / "case-dedup",
            run_name="merge-test-r01",
            env_dir=coop,
        )
        ids = [str(f.get("finding_id") or f.get("id") or "") for f in artifacts.verified_findings]
        assert ids == ["RCE_http://t/hack"], f"content dedup failed: {ids}"
        print("[2/7] realistic built-in id + same content -> deduped OK")

        stale = _coop_run(tmp / "case-stale", name="stale-coop")
        pointer = tmp / "case-stale" / "pointer.json"
        cs.write_pointer(stale, pointer_path=pointer)
        saved_pointer = cs.DEFAULT_POINTER
        cs.DEFAULT_POINTER = pointer
        try:
            artifacts = _scheduler_merge(
                [], tmp / "case-stale", run_name="plain-run", env_dir=None
            )
        finally:
            cs.DEFAULT_POINTER = saved_pointer
        assert list(artifacts.verified_findings) == [], "stale pointer contaminated artifacts"
        print("[3/7] stale pointer + unrelated run -> no contamination OK")

        workspace = tmp / "ws"
        derived = workspace / "vulnclaw-output" / "coop-x"
        derived.mkdir(parents=True)
        cs.record_finding(derived, title="derived rce", verified=True, evidence="e")
        saved_root = cs.WORKSPACE_ROOT
        cs.WORKSPACE_ROOT = workspace
        try:
            artifacts = _scheduler_merge(
                [], tmp / "case-derived", run_name="coop-x-r01", env_dir=None
            )
        finally:
            cs.WORKSPACE_ROOT = saved_root
        assert any(f.get("title") == "derived rce" for f in artifacts.verified_findings)
        print("[4/7] run-name derivation (learn/backfill naming) OK")

        merged = _learn_merge(tmp / "case-learn", coop)
        ids = [str(f.get("finding_id") or f.get("id") or "") for f in merged]
        assert "finding-001" in ids, f"learn path did not merge coop findings: {ids}"
        print("[5/7] manual learn path merges coop findings OK")

        cs.mark_findings_distilled("merge-test-r01", merged, ["lesson-x"], run_dir=coop)
        artifacts = _scheduler_merge([], tmp / "case-env2", run_name="merge-test-r02", env_dir=coop)
        assert list(artifacts.verified_findings) == [], "round 2 re-distilled unchanged finding"
        print("[6/7] M2: round 2 skips already-distilled finding OK")

        idea = cs.add_idea(coop, title="dead end sqli", hypothesis="no injection", round_num=1)
        cs.update_idea(coop, idea_id=idea["id"], status="refuted", result_summary="parameterized")
        artifacts = _scheduler_merge([], tmp / "case-deadend", run_name="merge-test-r03", env_dir=coop)
        failed = artifacts.failed_paths()
        assert any("dead end sqli" in name for name in failed), failed
        print("[7/7] refuted idea -> failed path (deadend lessons possible) OK")

    print("orchestrator + learn merge integration: PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())