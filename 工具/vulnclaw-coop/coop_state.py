#!/usr/bin/env python3
"""Shared state layer for the Claude <-> VulnClaw cooperative loop.

The module is imported by:
- ``coop_mcp.py`` (the MCP server loaded inside VulnClaw)
- ``coop-run`` (the planner/judge/executor orchestrator)
- the unit tests

The state directory is deliberately plain files so both agents (and humans)
can inspect every round without a database::

    vulnclaw-output/<run-name>/
      mission.json        contract: target, goal, scope, constraints
      ideas.json          idea board consumed by VulnClaw
      observations.jsonl  append-only notes written by VulnClaw
      findings.json       structured findings written by VulnClaw
      feedback.json       latest Claude judgement + next brief
      executor_state.json finished flag set by coop_finish
      coop_contract.md    text injected into VulnClaw's system prompt
      evidence/           raw evidence files
      rounds/round-NN/    brief / planner / judge / run summary per round
"""

from __future__ import annotations

import contextlib
import fcntl
import json
import os
import re
import sys
import tempfile
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import urlsplit

WORKSPACE_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_POINTER = WORKSPACE_ROOT / "vulnclaw-output" / ".coop_active.json"
DEFAULT_CATALOG = Path(__file__).resolve().with_name("tool_catalog.json")

IDEA_STATUSES = (
    "pending",
    "in_progress",
    "confirmed",
    "refuted",
    "blocked",
    "needs_claude",
)
FINDING_SEVERITIES = ("critical", "high", "medium", "low", "info")
MAX_IDEAS = 80
TERMINAL_STATUSES = ("goal_achieved", "stopped", "error", "max_rounds")


class CoopStateError(RuntimeError):
    """Raised when a coop state directory or record cannot be resolved."""


# ── basic helpers ────────────────────────────────────────────────────


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _as_path(value: Any) -> Path | None:
    if value is None:
        return None
    text = str(value).strip()
    return Path(text).expanduser() if text else None


def read_json(path: Path | str | None, default: Any = None) -> Any:
    if path is None:
        return default
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return default
    except Exception as exc:
        # 损坏的状态文件不能静默当空：保留 .corrupt 现场＋告警，避免队列/发现被无声重建。
        try:
            backup = Path(path).with_name(
                Path(path).name + f".corrupt-{datetime.now():%Y%m%d-%H%M%S}"
            )
            os.replace(path, backup)
            print(
                f"[coop_state] corrupt JSON in {path}: {exc}; preserved as {backup}",
                file=sys.stderr,
            )
        except OSError:
            print(f"[coop_state] corrupt JSON in {path}: {exc}", file=sys.stderr)
        return default


def write_json(path: Path | str, data: Any) -> None:
    """Atomically write JSON (temp file in the same directory + os.replace)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=path.name + ".", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
        os.replace(tmp_name, path)
    finally:
        with contextlib.suppress(OSError):
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)


def _append_line(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as handle:
        handle.write(json.dumps(payload, ensure_ascii=False) + "\n")


@contextlib.contextmanager
def run_lock(run_dir: Path | str):
    """Cross-process lock for one coop run directory."""
    path = Path(run_dir)
    path.mkdir(parents=True, exist_ok=True)
    with open(path / "coop.lock", "a+", encoding="utf-8") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def ensure_run_dir(run_dir: Path | str) -> Path:
    path = Path(run_dir).expanduser().resolve()
    path.mkdir(parents=True, exist_ok=True)
    (path / "evidence").mkdir(exist_ok=True)
    (path / "rounds").mkdir(exist_ok=True)
    return path


def write_pointer(
    run_dir: Path | str,
    *,
    run_id: str | None = None,
    pointer_path: Path | str | None = None,
    pid: int | None = None,
    status: str = "running",
) -> Path:
    """Point the VulnClaw-side MCP server at the active coop run."""
    target = Path(pointer_path).expanduser() if pointer_path else DEFAULT_POINTER
    resolved = Path(run_dir).expanduser().resolve()
    write_json(
        target,
        {
            "run_dir": str(resolved),
            "run_id": run_id or resolved.name,
            "updated_at": now_iso(),
            "pid": pid if pid is not None else os.getpid(),
            "status": status,
        },
    )
    return target


def _pid_alive(pid: Any) -> bool:
    try:
        number = int(pid)
    except (TypeError, ValueError):
        return False
    if number <= 0:
        return False
    try:
        os.kill(number, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except (OverflowError, OSError):
        return False
    return True


def check_pointer_takeover(
    pointer_path: Path | str,
    new_run_dir: Path | str,
    *,
    force: bool = False,
) -> tuple[bool, str]:
    """Guard the singleton pointer: refuse to hijack a live orchestrator.

    Allows takeover when the previous run is terminal, its orchestrator pid is
    dead, the pointer is legacy (no pid), or --force is given.
    """
    data = read_json(pointer_path, {}) or {}
    if not isinstance(data, dict) or not data.get("run_dir"):
        return True, "no active pointer"
    pointed = _as_path(data.get("run_dir"))
    if pointed is None:
        return True, "empty pointer"
    try:
        pointed_resolved = pointed.resolve()
        new_resolved = Path(new_run_dir).resolve()
    except OSError:
        return True, "pointer target unresolvable"
    if pointed_resolved == new_resolved:
        return True, "same run"
    state = read_json(pointed_resolved / "state.json", {}) or {}
    status = state.get("status") if isinstance(state, dict) else None
    if status != "running":
        return True, f"previous run status={status or 'unknown'}"
    pid = data.get("pid")
    if pid is None:
        return True, "legacy pointer without pid; treating as stale"
    if not _pid_alive(pid):
        return True, f"previous orchestrator pid={pid} not alive (stale pointer)"
    if force:
        return True, f"forced takeover of running run {pointed_resolved.name} (pid={pid})"
    return (
        False,
        f"coop run {pointed_resolved.name} is still running (pid={pid}); "
        "wait for it, use another --name, or pass --force",
    )


def clear_pointer_if_owner(pointer_path: Path | str, run_dir: Path | str) -> bool:
    """Clear the singleton pointer on exit, but only if it still points at us."""
    data = read_json(pointer_path, {}) or {}
    if not isinstance(data, dict):
        return False
    pointed = _as_path(data.get("run_dir"))
    if pointed is None:
        return False
    try:
        if pointed.resolve() != Path(run_dir).resolve():
            return False
    except OSError:
        return False
    write_json(
        pointer_path,
        {
            "run_dir": None,
            "run_id": data.get("run_id"),
            "pid": data.get("pid"),
            "cleared_at": now_iso(),
        },
    )
    return True


def ensure_active_run(run_dir: Path | str) -> None:
    """Refuse executor-side writes once the coop run reached a terminal state.

    Missing state.json (direct state-layer use / unit tests) is treated as active.
    Read-only views stay open so history can still be inspected.
    """
    state = read_json(Path(run_dir) / "state.json", None)
    if isinstance(state, dict) and state.get("status") in TERMINAL_STATUSES:
        raise CoopStateError(
            f"coop run is not active (status={state.get('status')}); "
            "executor writes are refused. Start a new coop-run or --resume."
        )


def resolve_run_dir(
    run_dir: str | Path | None = None, *, require_mission: bool = False
) -> Path:
    """Resolve the active coop state directory.

    Priority: explicit argument -> VULNCLAW_COOP_DIR -> pointer file.
    """
    candidates: list[Path] = []
    explicit = _as_path(run_dir)
    if explicit:
        candidates.append(explicit)
    env_dir = _as_path(os.environ.get("VULNCLAW_COOP_DIR"))
    if env_dir:
        candidates.append(env_dir)
    pointer = _as_path(os.environ.get("VULNCLAW_COOP_POINTER")) or DEFAULT_POINTER
    pointer_data = read_json(pointer, {})
    if isinstance(pointer_data, dict):
        pointed = _as_path(pointer_data.get("run_dir"))
        if pointed:
            candidates.append(pointed)

    for candidate in candidates:
        try:
            resolved = candidate.resolve()
        except OSError:
            continue
        if not resolved.is_dir():
            continue
        if require_mission and not (resolved / "mission.json").is_file():
            continue
        return resolved
    raise CoopStateError(
        "no active coop run directory; pass run_dir or set VULNCLAW_COOP_DIR"
    )


# ── mission ──────────────────────────────────────────────────────────


def load_mission(run_dir: Path | str) -> dict[str, Any]:
    data = read_json(Path(run_dir) / "mission.json", None)
    if not isinstance(data, dict):
        raise CoopStateError(f"mission.json missing or invalid in {run_dir}")
    return data


def write_mission(run_dir: Path | str, mission: dict[str, Any]) -> None:
    write_json(Path(run_dir) / "mission.json", mission)


# ── ideas ────────────────────────────────────────────────────────────


def _load_ideas_doc(run_dir: Path) -> dict[str, Any]:
    data = read_json(run_dir / "ideas.json", None)
    if isinstance(data, list):
        return {"version": 1, "ideas": data}
    if isinstance(data, dict):
        ideas = data.get("ideas")
        if isinstance(ideas, list):
            data.setdefault("version", 1)
            return data
    return {"version": 1, "ideas": []}


def _save_ideas_doc(run_dir: Path, doc: dict[str, Any]) -> None:
    doc["version"] = 1
    doc["updated_at"] = now_iso()
    write_json(run_dir / "ideas.json", doc)


def _next_idea_id(ideas: list[dict[str, Any]]) -> str:
    numbers: list[int] = []
    for idea in ideas:
        match = re.search(r"(\d+)$", str(idea.get("id", "")))
        if match:
            numbers.append(int(match.group(1)))
    return f"idea-{max(numbers, default=0) + 1:03d}"


def _normalize_priority(value: Any) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        number = 5
    return max(1, min(9, number))


def _host_of(value: Any) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    if "://" in text:
        return (urlsplit(text).hostname or "").lower()
    return text.split("/", 1)[0].split(":", 1)[0].lower()


def clamp_idea_target(raw_target: Any, mission_target: Any) -> tuple[Any, bool]:
    """Keep planner/judge ideas inside the mission target's host.

    Returns (target, clamped). Empty raw target falls back to the mission
    target; a different host is clamped back (prompt-injection scope guard).
    """
    if not str(raw_target or "").strip():
        return mission_target, False
    mission_host = _host_of(mission_target)
    raw_host = _host_of(raw_target)
    if mission_host and raw_host and raw_host != mission_host:
        return mission_target, True
    return raw_target, False


def add_idea(
    run_dir: Path | str,
    *,
    title: str,
    hypothesis: str = "",
    approach: str = "",
    tool_hints: Iterable[Any] | None = None,
    success_signals: Iterable[Any] | None = None,
    priority: Any = 5,
    parent_id: str | None = None,
    target: str | None = None,
    path: str | None = None,
    method: str | None = None,
    params: dict[str, Any] | None = None,
    risk: str = "low",
    created_by: str = "claude",
    round_num: int = 1,
    idea_id: str | None = None,
) -> dict[str, Any]:
    """Append one idea to the board (deduplicated by title+hypothesis)."""
    run_dir = Path(run_dir)
    title = str(title or "").strip()[:240]
    hypothesis = str(hypothesis or "").strip()[:2400]
    if not title:
        raise CoopStateError("idea title is required")
    ensure_active_run(run_dir)
    with run_lock(run_dir):
        doc = _load_ideas_doc(run_dir)
        ideas = doc["ideas"]
        key = (title.lower(), hypothesis.lower())
        for existing in ideas:
            existing_key = (
                str(existing.get("title", "")).lower(),
                str(existing.get("hypothesis", "")).lower(),
            )
            if existing_key == key:
                return {**existing, "_duplicate": True}
        if len(ideas) >= MAX_IDEAS:
            raise CoopStateError(f"idea cap reached ({MAX_IDEAS})")
        idea = {
            "id": idea_id or _next_idea_id(ideas),
            "round": int(round_num),
            "parent_id": parent_id,
            "title": title,
            "hypothesis": hypothesis,
            "approach": str(approach or "").strip()[:2400],
            "tool_hints": [str(item) for item in (tool_hints or [])][:20],
            "success_signals": [str(item) for item in (success_signals or [])][:20],
            "target": target,
            "path": path,
            "method": method,
            "params": params or {},
            "risk": risk if risk in ("low", "medium", "high") else "low",
            "priority": _normalize_priority(priority),
            "status": "pending",
            "attempts": 0,
            "created_by": created_by,
            "created_at": now_iso(),
            "updated_at": now_iso(),
            "result_summary": "",
            "evidence_paths": [],
            "confidence": None,
        }
        ideas.append(idea)
        _save_ideas_doc(run_dir, doc)
        _append_line(
            run_dir / "events.jsonl",
            {"ts": now_iso(), "type": "idea_added", "idea": _idea_brief(idea)},
        )
    return idea


def _idea_brief(idea: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": idea.get("id"),
        "title": idea.get("title"),
        "priority": idea.get("priority"),
        "status": idea.get("status"),
        "round": idea.get("round"),
        "parent_id": idea.get("parent_id"),
        "created_by": idea.get("created_by"),
    }


def list_ideas(run_dir: Path | str) -> list[dict[str, Any]]:
    return list(_load_ideas_doc(Path(run_dir))["ideas"])


def claim_next_idea(run_dir: Path | str) -> dict[str, Any]:
    """Atomically pick the highest-priority pending idea and mark it in_progress."""
    run_dir = Path(run_dir)
    ensure_active_run(run_dir)
    with run_lock(run_dir):
        doc = _load_ideas_doc(run_dir)
        ideas = doc["ideas"]
        state = read_json(run_dir / "executor_state.json", {})
        counts = Counter(str(item.get("status") or "pending") for item in ideas)
        if isinstance(state, dict) and state.get("finished"):
            return {
                "done": True,
                "reason": state.get("reason") or "executor_finished",
                "counts": dict(counts),
            }
        pending = [item for item in ideas if item.get("status") == "pending"]
        if not pending:
            return {
                "done": True,
                "reason": "no_pending_ideas",
                "counts": dict(counts),
                "hint": "All ideas have been processed. Call coop_progress, then coop_finish and FINAL.",
            }
        pending.sort(
            key=lambda item: (
                _normalize_priority(item.get("priority", 5)),
                str(item.get("id", "")),
            )
        )
        idea = pending[0]
        idea["status"] = "in_progress"
        idea["attempts"] = int(idea.get("attempts") or 0) + 1
        idea["claimed_at"] = now_iso()
        idea["updated_at"] = now_iso()
        _save_ideas_doc(run_dir, doc)
        counts_after = Counter(str(item.get("status") or "pending") for item in ideas)
        _append_line(
            run_dir / "observations.jsonl",
            {
                "ts": now_iso(),
                "kind": "idea_claimed",
                "idea_id": idea.get("id"),
                "status": "in_progress",
                "summary": f"claimed: {idea.get('title')}",
            },
        )
        return {
            "done": False,
            "idea": idea,
            "pending_remaining": len(pending) - 1,
            "counts": dict(counts_after),
            "next": "Execute this idea, then call coop_update_idea; call coop_next_idea again for the next pending idea.",
        }


def update_idea(
    run_dir: Path | str,
    *,
    idea_id: str,
    status: str,
    result_summary: str = "",
    evidence_paths: Iterable[Any] | None = None,
    confidence: float | None = None,
) -> dict[str, Any]:
    """Update one idea and append an observation."""
    run_dir = Path(run_dir)
    status = str(status or "").strip().lower()
    if status not in IDEA_STATUSES:
        raise CoopStateError(
            f"invalid idea status {status!r}; expected one of {', '.join(IDEA_STATUSES)}"
        )
    ensure_active_run(run_dir)
    with run_lock(run_dir):
        doc = _load_ideas_doc(run_dir)
        idea = next(
            (item for item in doc["ideas"] if str(item.get("id")) == str(idea_id)),
            None,
        )
        if idea is None:
            raise CoopStateError(f"unknown idea_id {idea_id!r}")
        idea["status"] = status
        if result_summary:
            idea["result_summary"] = str(result_summary).strip()[:6000]
        if evidence_paths is not None:
            idea["evidence_paths"] = [str(item) for item in evidence_paths][:50]
        if confidence is not None:
            try:
                idea["confidence"] = max(0.0, min(1.0, float(confidence)))
            except (TypeError, ValueError):
                pass
        idea["updated_at"] = now_iso()
        _save_ideas_doc(run_dir, doc)
        counts = Counter(str(item.get("status") or "pending") for item in doc["ideas"])
        observation = {
            "ts": now_iso(),
            "kind": "idea_update",
            "idea_id": idea_id,
            "status": status,
            "summary": str(result_summary or "")[:6000],
            "evidence_paths": list(idea.get("evidence_paths") or []),
            "confidence": idea.get("confidence"),
        }
        _append_line(run_dir / "observations.jsonl", observation)
    return {"ok": True, "idea": idea, "counts": dict(counts)}


# ── observations / findings / executor state ─────────────────────────


def append_observation(
    run_dir: Path | str,
    *,
    summary: str,
    kind: str = "note",
    idea_id: str | None = None,
    evidence_paths: Iterable[Any] | None = None,
    confidence: float | None = None,
) -> dict[str, Any]:
    run_dir = Path(run_dir)
    ensure_active_run(run_dir)
    record = {
        "ts": now_iso(),
        "kind": kind,
        "idea_id": idea_id,
        "summary": str(summary or "").strip()[:6000],
        "evidence_paths": [str(item) for item in (evidence_paths or [])][:50],
        "confidence": confidence,
    }
    with run_lock(run_dir):
        _append_line(run_dir / "observations.jsonl", record)
    return {"ok": True, "observation": record}


def _load_findings_doc(run_dir: Path) -> dict[str, Any]:
    data = read_json(run_dir / "findings.json", None)
    if isinstance(data, list):
        return {"version": 1, "findings": data}
    if isinstance(data, dict) and isinstance(data.get("findings"), list):
        data.setdefault("version", 1)
        return data
    return {"version": 1, "findings": []}


def record_finding(
    run_dir: Path | str,
    *,
    title: str,
    severity: str = "medium",
    vuln_type: str = "",
    evidence: str = "",
    verified: bool = False,
    endpoint: str | None = None,
    reproduction_steps: Iterable[Any] | None = None,
    idea_id: str | None = None,
    evidence_paths: Iterable[Any] | None = None,
) -> dict[str, Any]:
    run_dir = Path(run_dir)
    title = str(title or "").strip()[:240]
    if not title:
        raise CoopStateError("finding title is required")
    severity = str(severity or "medium").strip().lower()
    if severity not in FINDING_SEVERITIES:
        severity = "info"
    ensure_active_run(run_dir)
    with run_lock(run_dir):
        doc = _load_findings_doc(run_dir)
        findings = doc["findings"]
        for existing in findings:
            if (
                str(existing.get("title", "")).lower() == title.lower()
                and str(existing.get("endpoint") or "") == str(endpoint or "")
            ):
                if verified and not existing.get("verified"):
                    # candidate → verified 升级：去重不能阻断确认路径。
                    existing["verified"] = True
                    existing["status"] = "verified"
                    if evidence:
                        existing["evidence"] = str(evidence).strip()[:6000]
                    if reproduction_steps is not None:
                        merged = list(existing.get("reproduction_steps") or [])
                        for step in reproduction_steps:
                            text = str(step)
                            if text not in merged:
                                merged.append(text)
                        existing["reproduction_steps"] = merged[:30]
                    if evidence_paths is not None:
                        merged_paths = list(existing.get("evidence_paths") or [])
                        for item in evidence_paths:
                            text = str(item)
                            if text not in merged_paths:
                                merged_paths.append(text)
                        existing["evidence_paths"] = merged_paths[:50]
                    if idea_id:
                        existing["idea_id"] = idea_id
                    existing["updated_at"] = now_iso()
                    doc["updated_at"] = now_iso()
                    write_json(run_dir / "findings.json", doc)
                    _append_line(
                        run_dir / "observations.jsonl",
                        {
                            "ts": now_iso(),
                            "kind": "finding",
                            "idea_id": existing.get("idea_id"),
                            "status": "verified",
                            "summary": f"upgraded to verified: {title}",
                            "evidence_paths": existing.get("evidence_paths") or [],
                        },
                    )
                    _append_line(
                        run_dir / "events.jsonl",
                        {
                            "ts": now_iso(),
                            "type": "finding_upgraded",
                            "finding": {
                                "id": existing.get("id"),
                                "title": title,
                                "verified": True,
                            },
                        },
                    )
                    return {"ok": True, "finding": existing, "upgraded": True, "total": len(findings)}
                return {**existing, "_duplicate": True}
        numbers = []
        for item in findings:
            match = re.search(r"(\d+)$", str(item.get("id", "")))
            if match:
                numbers.append(int(match.group(1)))
        finding = {
            "id": f"finding-{max(numbers, default=0) + 1:03d}",
            "title": title,
            "severity": severity,
            "vuln_type": str(vuln_type or "").strip()[:120],
            "endpoint": endpoint,
            "evidence": str(evidence or "").strip()[:6000],
            "verified": bool(verified),
            "status": "verified" if verified else "candidate",
            "reproduction_steps": [str(item) for item in (reproduction_steps or [])][:30],
            "idea_id": idea_id,
            "evidence_paths": [str(item) for item in (evidence_paths or [])][:50],
            "source": "vulnclaw",
            "created_at": now_iso(),
        }
        findings.append(finding)
        doc["version"] = 1
        doc["updated_at"] = now_iso()
        write_json(run_dir / "findings.json", doc)
        _append_line(
            run_dir / "observations.jsonl",
            {
                "ts": now_iso(),
                "kind": "finding",
                "idea_id": idea_id,
                "status": finding["status"],
                "summary": f"{finding['severity']} {title}: {finding['evidence'][:500]}",
                "evidence_paths": finding["evidence_paths"],
            },
        )
        _append_line(
            run_dir / "events.jsonl",
            {
                "ts": now_iso(),
                "type": "finding_recorded",
                "finding": {
                    "id": finding["id"],
                    "title": finding["title"],
                    "severity": finding["severity"],
                    "verified": finding["verified"],
                },
            },
        )
    return {"ok": True, "finding": finding, "total": len(findings)}


def list_findings(run_dir: Path | str) -> list[dict[str, Any]]:
    return list(_load_findings_doc(Path(run_dir))["findings"])


# ── distillation adapter ─────────────────────────────────────────────

DISTILL_EVIDENCE_LIMIT = 4000
DISTILL_MAX_FINDINGS = 20
DISTILL_MAX_STEPS = 12
DISTILL_ENDPOINT_LIMIT = 500
DISTILL_VULN_TYPE_LIMIT = 120


def coop_dir_for_run(run_name: str | None) -> Path | None:
    """Derive the coop state dir from a VulnClaw round run name.

    coop-run names each executor round ``<coop-run>-rNN``; the shared state
    lives in the sibling ``vulnclaw-output/<coop-run>`` directory. Binding the
    merge to the current run name avoids stale-pointer / parallel-run
    contamination.
    """
    name = str(run_name or "").strip()
    match = re.match(r"^(.*)-r\d{2,}$", name)
    if not match:
        return None
    candidate = WORKSPACE_ROOT / "vulnclaw-output" / match.group(1)
    try:
        if (candidate / "findings.json").is_file():
            return candidate
    except OSError:
        return None
    return None


def _distill_source_dir(
    run_dir: Path | str | None, run_name: str | None
) -> Path | None:
    """Explicit run_dir > run-name derivation > VULNCLAW_COOP_DIR (no pointer)."""
    return (
        _as_path(run_dir)
        or coop_dir_for_run(run_name)
        or _as_path(os.environ.get("VULNCLAW_COOP_DIR"))
    )


def distilled_finding_ids(
    run_dir: Path | str | None = None, *, run_name: str | None = None
) -> set[str]:
    """Finding ids already distilled for this coop run (M2 dedup marker)."""
    try:
        resolved = _distill_source_dir(run_dir, run_name)
        if resolved is None:
            return set()
        marker = read_json(resolved / "distilled_findings.json", {})
        if not isinstance(marker, dict):
            return set()
        return {str(key) for key in marker}
    except Exception:
        return set()


def mark_findings_distilled(
    run_id: str,
    findings: Iterable[Any],
    lesson_ids: Iterable[str] = (),
    *,
    run_dir: Path | str | None = None,
) -> None:
    """Record which coop findings were distilled, with provenance backlinks.

    Written after a successful distillation pass so later rounds skip
    unchanged findings (M2) and each lesson can be traced back to its coop
    findings.json via ``distilled_findings.json``. Never raises.
    """
    try:
        resolved = _distill_source_dir(run_dir, run_id)
        if resolved is None:
            return
        coop_findings = [
            f
            for f in findings
            if isinstance(f, dict) and f.get("source") == "coop" and f.get("finding_id")
        ]
        if not coop_findings:
            return
        lessons = [str(lid) for lid in lesson_ids]
        with run_lock(resolved):
            marker = read_json(resolved / "distilled_findings.json", {})
            if not isinstance(marker, dict):
                marker = {}
            for finding in coop_findings:
                fid = str(finding["finding_id"])
                entry = marker.get(fid) if isinstance(marker.get(fid), dict) else {}
                entry.update(
                    {
                        "run_id": str(run_id),
                        "coop_dir": str(resolved),
                        "distilled_at": now_iso(),
                        "lesson_ids": sorted(
                            set(entry.get("lesson_ids", [])) | set(lessons)
                        ),
                    }
                )
                marker[fid] = entry
            write_json(resolved / "distilled_findings.json", marker)
    except Exception:
        return


def coop_failed_paths(
    run_dir: Path | str | None = None, *, run_name: str | None = None
) -> list[dict[str, Any]]:
    """Map refuted/blocked coop ideas to distiller failed-path records.

    Enables deadend lessons from the coop loop: the distiller accepts
    candidates citing a recorded failed path name. Read-only; never raises.
    """
    try:
        resolved = _distill_source_dir(run_dir, run_name)
        if resolved is None:
            return []
        ideas = _load_ideas_doc(resolved)["ideas"]
        paths: list[dict[str, Any]] = []
        for idea in ideas:
            if not isinstance(idea, dict):
                continue
            if idea.get("status") not in ("refuted", "blocked"):
                continue
            title = str(idea.get("title") or "").strip()
            if not title:
                continue
            summary = str(idea.get("result_summary") or "").strip()
            name = f"{title}: {summary}" if summary else title
            paths.append(
                {
                    "name": name[:300],
                    "status": "failed",
                    "source": "coop",
                    "idea_id": str(idea.get("id") or ""),
                }
            )
            if len(paths) >= DISTILL_MAX_FINDINGS:
                break
        return paths
    except Exception:
        return []


def verified_findings_for_distillation(
    run_dir: Path | str | None = None,
    *,
    run_name: str | None = None,
    skip_distilled: bool = True,
) -> list[dict[str, Any]]:
    """Return verified coop findings as distiller-compatible evidence dicts.

    VulnClaw's experience distiller only reads built-in session findings;
    results recorded via ``coop_record_finding`` live in this state layer.
    Resolution: explicit ``run_dir`` > ``run_name`` derivation >
    ``VULNCLAW_COOP_DIR``. Deliberately no pointer fallback: distillation must
    only see findings belonging to the run being distilled. Findings already
    distilled for this coop run are skipped (``skip_distilled``) so multi-round
    runs do not re-distill unchanged evidence. Each dict carries provenance
    (``coop_run_dir`` / ``path``). Read-only; never raises.
    """
    try:
        resolved = _distill_source_dir(run_dir, run_name)
        if resolved is None:
            return []
        findings = _load_findings_doc(resolved)["findings"]
        done = distilled_finding_ids(run_dir=resolved) if skip_distilled else set()
        merged: list[dict[str, Any]] = []
        for finding in findings:
            if not isinstance(finding, dict):
                continue
            if not (
                finding.get("verified") is True or finding.get("status") == "verified"
            ):
                continue
            finding_id = str(finding.get("id") or "").strip()
            if not finding_id or finding_id in done:
                continue
            steps = finding.get("reproduction_steps")
            if not isinstance(steps, list):
                steps = []
            merged.append(
                {
                    "finding_id": finding_id,
                    "title": str(finding.get("title") or "")[:240],
                    "severity": str(finding.get("severity") or "info"),
                    "vuln_type": str(finding.get("vuln_type") or "")[
                        :DISTILL_VULN_TYPE_LIMIT
                    ],
                    "endpoint": str(finding.get("endpoint") or "")[
                        :DISTILL_ENDPOINT_LIMIT
                    ],
                    "evidence": str(finding.get("evidence") or "")[
                        :DISTILL_EVIDENCE_LIMIT
                    ],
                    "reproduction_steps": [
                        str(step)[:500] for step in steps[:DISTILL_MAX_STEPS]
                    ],
                    "verified": True,
                    "status": "verified",
                    "source": "coop",
                    "coop_run_dir": str(resolved),
                    "path": str(resolved / "findings.json"),
                }
            )
            if len(merged) >= DISTILL_MAX_FINDINGS:
                break
        return merged
    except Exception:
        return []


def finish_executor(run_dir: Path | str, reason: str = "queue_exhausted") -> dict[str, Any]:
    run_dir = Path(run_dir)
    ensure_active_run(run_dir)
    state = {
        "finished": True,
        "reason": str(reason or "queue_exhausted")[:500],
        "finished_at": now_iso(),
    }
    with run_lock(run_dir):
        write_json(run_dir / "executor_state.json", state)
        _append_line(
            run_dir / "events.jsonl",
            {"ts": now_iso(), "type": "executor_finished", "reason": state["reason"]},
        )
    return {"ok": True, **state}


def reset_executor_state(run_dir: Path | str) -> None:
    run_dir = Path(run_dir)
    with run_lock(run_dir):
        write_json(
            run_dir / "executor_state.json",
            {"finished": False, "reason": "", "reset_at": now_iso()},
        )


def _tail_lines(path: Path, limit: int) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    records: list[dict[str, Any]] = []
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    for line in lines[-limit:]:
        data = read_json_text(line)
        if isinstance(data, dict):
            records.append(data)
    return records


def read_json_text(text: str) -> Any:
    try:
        return json.loads(text)
    except Exception:
        return None


def progress_summary(run_dir: Path | str, *, latest: int = 5) -> dict[str, Any]:
    run_dir = Path(run_dir)
    ideas = list_ideas(run_dir)
    findings = list_findings(run_dir)
    counts = Counter(str(item.get("status") or "pending") for item in ideas)
    verified = [item for item in findings if item.get("verified")]
    pending = [
        _idea_brief(item) for item in ideas if item.get("status") == "pending"
    ]
    pending.sort(key=lambda item: (_normalize_priority(item.get("priority", 5)), str(item.get("id"))))
    return {
        "run_dir": str(run_dir),
        "ideas": {
            "total": len(ideas),
            "counts": dict(counts),
            "pending": pending,
            "in_progress": [
                _idea_brief(item)
                for item in ideas
                if item.get("status") == "in_progress"
            ],
        },
        "findings": {
            "total": len(findings),
            "verified": len(verified),
            "candidate": len(findings) - len(verified),
            "items": [
                {
                    "id": item.get("id"),
                    "title": item.get("title"),
                    "severity": item.get("severity"),
                    "status": item.get("status"),
                    "endpoint": item.get("endpoint"),
                }
                for item in findings[:20]
            ],
        },
        "observations": _tail_lines(run_dir / "observations.jsonl", latest),
        "executor": read_json(run_dir / "executor_state.json", {}),
    }


def mission_summary(run_dir: Path | str) -> dict[str, Any]:
    run_dir = Path(run_dir)
    mission = load_mission(run_dir)
    state = read_json(run_dir / "state.json", {}) or {}
    return {
        "mission": mission,
        "run_status": state.get("status") if isinstance(state, dict) else "unknown",
        "progress": progress_summary(run_dir, latest=3),
        "protocol": [
            "coop_mission -> cooperative contract and queue summary",
            "coop_next_idea -> claim the next pending idea",
            "coop_update_idea -> write status/result/evidence paths",
            "coop_record_finding -> write a verified or candidate finding",
            "coop_add_idea -> add a follow-up idea discovered during execution",
            "coop_progress -> compact progress view",
            "coop_tool_catalog -> tool routing index (query by task or tool name)",
            "coop_finish -> mark the executor queue finished",
        ],
    }


# ── tool catalog ─────────────────────────────────────────────────────


def _load_catalog() -> dict[str, Any]:
    data = read_json(DEFAULT_CATALOG, None)
    if not isinstance(data, dict):
        return {"channels": {}, "entries": []}
    return data


def catalog_summary() -> dict[str, Any]:
    catalog = _load_catalog()
    entries = catalog.get("entries") or []
    categories = sorted({str(item.get("category", "")) for item in entries if item.get("category")})
    return {
        "channels": catalog.get("channels") or {},
        "categories": categories,
        "entry_count": len(entries),
        "entries": [
            {
                "id": item.get("id"),
                "name": item.get("name"),
                "category": item.get("category"),
            }
            for item in entries
            if isinstance(item, dict)
        ],
        "usage": "Call coop_tool_catalog('<task or tool keywords>') for matching tool routes; use hs_find_tools for live HexStrike discovery.",
    }


def search_catalog(query: str = "", limit: int = 8) -> dict[str, Any]:
    catalog = _load_catalog()
    entries = [item for item in (catalog.get("entries") or []) if isinstance(item, dict)]
    query = str(query or "").strip().lower()
    if not query:
        return catalog_summary()
    tokens = [token for token in re.findall(r"[a-z0-9_+.-]+", query) if token]
    scored: list[tuple[int, dict[str, Any]]] = []
    for entry in entries:
        entry_id = str(entry.get("id", "")).lower()
        name = str(entry.get("name", "")).lower()
        category = str(entry.get("category", "")).lower()
        keywords = " ".join(str(item).lower() for item in (entry.get("keywords") or []))
        blob = " ".join(
            str(entry.get(key, "")).lower()
            for key in ("when", "invoke", "example", "hs_query", "host_command")
        )
        score = 0
        for token in tokens:
            if token == entry_id or token == name:
                score += 8
            elif token in entry_id or token in name:
                score += 5
            if token in category:
                score += 4
            if token in keywords:
                score += 3
            if token in blob:
                score += 1
        if query in entry_id or query in name:
            score += 6
        if score:
            scored.append((score, entry))
    scored.sort(key=lambda pair: (-pair[0], str(pair[1].get("id", ""))))
    matches = []
    for _, entry in scored[: max(1, min(int(limit or 8), 20))]:
        matches.append(
            {
                "id": entry.get("id"),
                "name": entry.get("name"),
                "category": entry.get("category"),
                "when": entry.get("when"),
                "channel": entry.get("channel"),
                "invoke": entry.get("invoke"),
                "hs_query": entry.get("hs_query"),
                "host_command": entry.get("host_command"),
                "example": entry.get("example"),
            }
        )
    return {
        "query": query,
        "matches": matches,
        "note": "Use hs_find_tools(query) to discover the live HexStrike tool names, then hs_call(name, arguments). Host-side tools run through shell_command/python_execute/fetch.",
    }


# ── system-prompt contract ───────────────────────────────────────────


def coop_contract(run_dir: Path | str) -> str:
    """Return the compact contract injected into VulnClaw's system prompt."""
    run_dir = Path(run_dir).expanduser().resolve()
    try:
        mission = load_mission(run_dir)
    except CoopStateError:
        mission = {}
    goal = mission.get("goal") or "advance the testing objective"
    return "\n".join(
        [
            "## Cooperative executor mode (ACTIVE)",
            "You are the execution half of a two-agent loop. Claude plans and judges; you execute and report.",
            f"Coop state directory: `{run_dir}`",
            "The `coop_*` MCP tools are the shared control plane. Use them for every idea:",
            "1. Call `coop_mission` once to read the mission, constraints, and queue summary.",
            "2. Loop: `coop_next_idea` -> execute the idea with the best available tools -> "
            "`coop_update_idea` -> optionally `coop_record_finding` / `coop_add_idea` -> repeat.",
            "3. Do not stop after the first idea. Keep claiming until `coop_next_idea` returns done, "
            "the goal is proven, or you hit a real blocker.",
            "4. Record negative results as `refuted` and hard blockers as `blocked`; record a new "
            "hypothesis with `coop_add_idea` instead of silently abandoning it.",
            "5. Tool routing: call `coop_tool_catalog(<task keywords>)` and/or `hs_find_tools` before "
            "choosing a tool. Use host-side `fetch`/`http_probe_batch`/`python_execute` for services on "
            "127.0.0.1; use HexStrike `hs_call` for Kali tools; use `rea`, pwn-mcp, `sage_*`, and "
            "`cyberchef_*` for reverse/pwn/crypto work.",
            "6. Write raw evidence under the coop `evidence/` directory (or VulnClaw's evidence store) "
            "and pass the paths to `coop_update_idea`/`coop_record_finding`.",
            "7. When the queue is empty or the goal is met: `coop_progress` -> `coop_finish` -> write "
            "`FINAL:` with evidence ids or paths.",
            f"Goal: {goal}",
        ]
    )
