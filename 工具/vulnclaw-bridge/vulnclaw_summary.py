#!/usr/bin/env python3
"""Collect a compact, stable summary from a VulnClaw run."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def read_json(path: Path | None) -> Any:
    if not path:
        return None
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except Exception:
        return None


def newest_main_session(
    sessions_dir: Path, after_ts: float = 0.0, run_name: str | None = None
) -> Path | None:
    # 优先按文件名/内容里的 run 名精确归属；找不到才退回时间窗（并发下可能拿错）。
    if run_name:
        exact = sorted(
            (p for p in sessions_dir.glob("*.json") if run_name in p.name),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        if exact:
            return exact[0]
    best: tuple[float, Path] | None = None
    for path in sessions_dir.glob("*.json"):
        if path.name.startswith("subagent_"):
            continue
        try:
            mtime = path.stat().st_mtime
        except OSError:
            continue
        if mtime < after_ts - 20:
            continue
        if best is None or mtime > best[0]:
            best = (mtime, path)
    return best[1] if best else None


def find_artifacts_dir(runs_dirs: list[Path], name: str, after_ts: float) -> tuple[Path | None, Path | None]:
    """Return (artifacts_dir, bridge_run_dir).

    精确匹配优先：runs_dir/<name>/summary.json 存在时直接归属本 run，
    避免并发运行时按 mtime 拿到别的 run 的产物。
    """
    bridge_dir = None
    for root in runs_dirs:
        candidate = root / name
        if candidate.is_dir():
            bridge_dir = candidate
            break
    if bridge_dir is not None and (bridge_dir / "summary.json").is_file():
        return bridge_dir, bridge_dir

    candidates: list[tuple[float, Path]] = []
    for root in runs_dirs:
        for summary_path in root.glob("*/summary.json"):
            try:
                mtime = summary_path.stat().st_mtime
            except OSError:
                continue
            if mtime >= after_ts - 20:
                candidates.append((mtime, summary_path.parent))
    if candidates:
        candidates.sort(key=lambda item: item[0], reverse=True)
        return candidates[0][1], bridge_dir or candidates[0][1]
    return bridge_dir, bridge_dir


def _short(value: Any, limit: int = 240) -> str:
    text = str(value or "").replace("\n", " ").strip()
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _finding_view(f: dict[str, Any]) -> dict[str, Any]:
    return {
        "title": _short(f.get("title"), 120),
        "severity": f.get("severity"),
        "type": f.get("vuln_type") or f.get("type"),
        "verified": f.get("verified"),
        "status": f.get("lifecycle_status"),
        "evidence": _short(f.get("evidence"), 300),
    }


def collect(
    run_dir: Path | None,
    artifacts_dir: Path | None,
    session_path: Path | None,
    bridge_log: Path | None = None,
) -> tuple[dict[str, Any], str]:
    summary = read_json(artifacts_dir / "summary.json") if artifacts_dir else None
    summary = summary if isinstance(summary, dict) else {}

    state_path: Path | None = None
    if run_dir:
        states = list(run_dir.glob("targets/*/state/current.json"))
        if states:
            state_path = max(states, key=lambda p: p.stat().st_mtime)
    state = read_json(state_path) if state_path else None
    session = read_json(session_path) if session_path else None
    source = state if isinstance(state, dict) else (session if isinstance(session, dict) else {})

    findings = source.get("findings") or []
    if not isinstance(findings, list):
        findings = []
    counts = summary.get("findings") if isinstance(summary.get("findings"), dict) else {}
    verified = [f for f in findings if isinstance(f, dict) and (
        f.get("verified") is True
        or str(f.get("lifecycle_status") or "").lower() in {"verified", "confirmed"}
    )]
    verified_count = int(counts.get("verified", len(verified)))
    candidate_count = int(counts.get("candidates", max(0, len(findings) - verified_count)))
    total_count = int(counts.get("total", len(findings)))

    facts = ((source.get("reasoning") or {}).get("facts") or [])
    if not isinstance(facts, list):
        facts = []
    violations = source.get("constraint_violations") or []
    if not isinstance(violations, list):
        violations = []
    steps = source.get("step_records") or []
    if not isinstance(steps, list):
        steps = []
    reflexion = source.get("reflexion_snapshot") or {}
    consecutive_failures = reflexion.get("consecutive_failures") if isinstance(reflexion, dict) else None

    agent_state = source.get("agent_state") or {}
    final_answer = _short(agent_state.get("final_answer"), 4000) if isinstance(agent_state, dict) else ""
    tool_calls = []
    evidence = []
    if isinstance(agent_state, dict):
        for call in (agent_state.get("tool_calls") or [])[:20]:
            if not isinstance(call, dict):
                continue
            tool_calls.append(
                {
                    "tool": call.get("tool"),
                    "status": call.get("status"),
                    "key_args": _short(call.get("key_args"), 220),
                    "summary": _short(call.get("summary"), 320),
                }
            )
        for item in (agent_state.get("evidence") or [])[:20]:
            if not isinstance(item, dict):
                continue
            evidence.append(
                {
                    "id": item.get("id"),
                    "tool": item.get("tool"),
                    "status": item.get("status"),
                    "summary": _short(item.get("summary"), 600),
                }
            )
    pending_questions = []
    if isinstance(agent_state, dict):
        pending_questions = [
            _short(q, 600) for q in (agent_state.get("pending_questions") or [])[:5]
        ]

    report_path = summary.get("report_path")
    if not report_path and artifacts_dir:
        candidate = artifacts_dir / "report.md"
        if candidate.exists():
            report_path = str(candidate)

    findings_preview = [_finding_view(f) for f in findings[:10] if isinstance(f, dict)]
    verified_preview = [_finding_view(f) for f in verified[:10] if isinstance(f, dict)]
    candidate_preview = [
        _finding_view(f)
        for f in findings
        if isinstance(f, dict) and f not in verified
    ][:10]

    result = {
        "target": summary.get("target") or source.get("target"),
        "phase": source.get("phase") or source.get("lifecycle_status"),
        "findings": {
            "verified": verified_count,
            "candidates": candidate_count,
            "total": total_count,
        },
        "verified_findings": verified_preview,
        "candidate_findings": candidate_preview,
        "findings_preview": findings_preview,
        "facts": [
            {
                "source": f.get("source"),
                "confidence": f.get("confidence"),
                "value": _short(f.get("value"), 300),
            }
            for f in facts[:12]
        ],
        "constraint_violations": [_short(v, 300) for v in violations[:10]],
        "steps": len(steps),
        "consecutive_failures": consecutive_failures,
        "final_answer": final_answer,
        "tool_calls": tool_calls,
        "tool_call_count": len(tool_calls),
        "evidence": evidence,
        "pending_questions": pending_questions,
        "exit_code": summary.get("exit_code"),
        "exit_code_meaning": summary.get("exit_code_meaning"),
        "report_path": report_path,
        "artifacts_dir": str(artifacts_dir) if artifacts_dir else None,
        "run_dir": str(run_dir) if run_dir else None,
        "session_json": str(session_path) if session_path else None,
        "state_json": str(state_path) if state_path else None,
        "bridge_log": str(bridge_log) if bridge_log else None,
    }

    lines = [
        "# VulnClaw run summary",
        "",
        f"- target: `{result['target']}`",
        f"- phase: `{result['phase']}`",
        f"- findings: verified={verified_count}, candidates={candidate_count}, total={total_count}",
        f"- steps: {len(steps)}, tool_calls: {len(tool_calls)}",
        f"- exit: `{result['exit_code']}` ({result['exit_code_meaning']})",
    ]
    if consecutive_failures:
        lines.append(f"- consecutive_failures: {consecutive_failures}")
    if result["constraint_violations"]:
        lines.append("")
        lines.append("## Constraint violations")
        lines.extend(f"- {v}" for v in result["constraint_violations"])
    if result["facts"]:
        lines.append("")
        lines.append("## Facts")
        lines.extend(
            f"- [{f.get('source')}] {f.get('value')}" for f in result["facts"][:8]
        )
    if result["evidence"]:
        lines.append("")
        lines.append("## Evidence")
        lines.extend(
            f"- `{e.get('id')}` {e.get('tool')} ({e.get('status')}) — {e.get('summary')}"
            for e in result["evidence"]
        )
    if result["pending_questions"]:
        lines.append("")
        lines.append("## Pending questions")
        lines.extend(f"- {q}" for q in result["pending_questions"])
    if result["tool_calls"]:
        lines.append("")
        lines.append("## Tool calls")
        lines.extend(
            f"- `{c.get('tool')}` ({c.get('status')}) — {c.get('summary')}"
            for c in result["tool_calls"]
        )
    if result["findings_preview"]:
        lines.append("")
        lines.append("## Findings (preview)")
        for f in result["findings_preview"]:
            lines.append(
                f"- **{f.get('severity')} / {f.get('title')}** ({f.get('status')}) — {f.get('evidence')}"
            )
    if result["final_answer"]:
        lines.append("")
        lines.append("## Final answer")
        lines.append(result["final_answer"])
    lines.extend(
        [
            "",
            "## Paths",
            f"- artifacts: `{result['artifacts_dir']}`",
            f"- report: `{result['report_path']}`",
            f"- session: `{result['session_json']}`",
            f"- state: `{result['state_json']}`",
            f"- bridge log: `{result['bridge_log']}`",
        ]
    )
    return result, "\n".join(lines).strip() + "\n"


if __name__ == "__main__":
    import sys

    if len(sys.argv) < 2:
        print("usage: vulnclaw_summary.py <run_dir> [artifacts_dir] [session_json]", file=sys.stderr)
        raise SystemExit(2)
    run_dir = Path(sys.argv[1])
    artifacts_dir = Path(sys.argv[2]) if len(sys.argv) > 2 else run_dir
    session_path = Path(sys.argv[3]) if len(sys.argv) > 3 else None
    data, md = collect(run_dir, artifacts_dir, session_path)
    print(md)
