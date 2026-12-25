#!/usr/bin/env python3
"""MCP control-plane server for the Claude <-> VulnClaw cooperative loop.

VulnClaw launches this server over stdio (see ``~/.vulnclaw/config.yaml`` and
``apply_vulnclaw_coop.sh``).  The active coop run is resolved from
``VULNCLAW_COOP_DIR`` or the pointer file configured in the MCP server env.

Run standalone for a smoke test::

    VULNCLAW_COOP_DIR=/path/to/run python coop_mcp.py
"""

from __future__ import annotations

import json
from typing import Any

from mcp.server.fastmcp import FastMCP

from coop_state import (
    add_idea,
    append_observation,
    claim_next_idea,
    coop_contract,
    finish_executor,
    mission_summary,
    progress_summary,
    read_json,
    record_finding,
    resolve_run_dir,
    search_catalog,
    update_idea,
)

mcp = FastMCP(
    "coop",
    instructions=(
        "Cooperative executor control plane. Claude plans and judges; VulnClaw executes. "
        "Use coop_mission first, claim work with coop_next_idea, write results with "
        "coop_update_idea / coop_record_finding, add follow-ups with coop_add_idea, and "
        "finish with coop_finish."
    ),
    log_level="WARNING",
)


def _dump(data: Any) -> str:
    return json.dumps(data, ensure_ascii=False, indent=2)


def _error(exc: Exception) -> str:
    return _dump({"ok": False, "error": str(exc)})


def _run_dir(run_dir: str | None) -> str:
    return str(resolve_run_dir(run_dir, require_mission=True))


@mcp.tool(
    description=(
        "Read the cooperative mission, scope constraints, success criteria, queue summary "
        "and protocol. Call this once at the start of a coop run."
    )
)
def coop_mission(run_dir: str | None = None) -> str:
    try:
        root = _run_dir(run_dir)
        return _dump(mission_summary(root))
    except Exception as exc:  # noqa: BLE001 - surface errors to the executor
        return _error(exc)


@mcp.tool(
    description=(
        "Claim the highest-priority pending idea from Claude's queue. Returns done=true "
        "when the queue is empty or the executor has finished. Call repeatedly until done."
    )
)
def coop_next_idea(run_dir: str | None = None) -> str:
    try:
        root = _run_dir(run_dir)
        return _dump(claim_next_idea(root))
    except Exception as exc:
        return _error(exc)


@mcp.tool(
    description=(
        "Write the result of the currently claimed idea. status must be one of: "
        "confirmed, refuted, blocked, needs_claude, in_progress, pending. Include a concise "
        "result_summary and evidence_paths (raw evidence files)."
    )
)
def coop_update_idea(
    idea_id: str,
    status: str,
    result_summary: str = "",
    evidence_paths: list[str] | None = None,
    confidence: float | None = None,
    run_dir: str | None = None,
) -> str:
    try:
        root = _run_dir(run_dir)
        result = update_idea(
            root,
            idea_id=idea_id,
            status=status,
            result_summary=result_summary,
            evidence_paths=evidence_paths,
            confidence=confidence,
        )
        return _dump(result)
    except Exception as exc:
        return _error(exc)


@mcp.tool(
    description=(
        "Add a new follow-up idea discovered while executing (autonomous iteration). "
        "Use parent_id to link it to the idea that produced it."
    )
)
def coop_add_idea(
    title: str,
    hypothesis: str = "",
    approach: str = "",
    tool_hints: list[str] | None = None,
    success_signals: list[str] | None = None,
    priority: int = 5,
    parent_id: str | None = None,
    target: str | None = None,
    path: str | None = None,
    method: str | None = None,
    params: dict[str, Any] | None = None,
    risk: str = "low",
    run_dir: str | None = None,
) -> str:
    try:
        root = _run_dir(run_dir)
        idea = add_idea(
            root,
            title=title,
            hypothesis=hypothesis,
            approach=approach,
            tool_hints=tool_hints,
            success_signals=success_signals,
            priority=priority,
            parent_id=parent_id,
            target=target,
            path=path,
            method=method,
            params=params,
            risk=risk,
            created_by="vulnclaw",
            round_num=0,
        )
        return _dump({"ok": True, "idea": idea, "duplicate": bool(idea.get("_duplicate"))})
    except Exception as exc:
        return _error(exc)


@mcp.tool(
    description=(
        "Record a structured finding. verified=true only when a minimal reproduction is "
        "confirmed; otherwise it is stored as a candidate. Attach evidence_paths and "
        "reproduction_steps so Claude can judge it."
    )
)
def coop_record_finding(
    title: str,
    severity: str = "medium",
    vuln_type: str = "",
    evidence: str = "",
    verified: bool = False,
    endpoint: str | None = None,
    reproduction_steps: list[str] | None = None,
    idea_id: str | None = None,
    evidence_paths: list[str] | None = None,
    run_dir: str | None = None,
) -> str:
    try:
        root = _run_dir(run_dir)
        result = record_finding(
            root,
            title=title,
            severity=severity,
            vuln_type=vuln_type,
            evidence=evidence,
            verified=verified,
            endpoint=endpoint,
            reproduction_steps=reproduction_steps,
            idea_id=idea_id,
            evidence_paths=evidence_paths,
        )
        return _dump(result)
    except Exception as exc:
        return _error(exc)


@mcp.tool(
    description=(
        "Compact progress view: idea counts, pending/in-progress ideas, findings and the "
        "latest observations. Use before finishing or when deciding the next step."
    )
)
def coop_progress(run_dir: str | None = None) -> str:
    try:
        root = _run_dir(run_dir)
        return _dump(progress_summary(root, latest=8))
    except Exception as exc:
        return _error(exc)


@mcp.tool(
    description=(
        "Return Claude's latest feedback (assessment, next_brief) and the executor contract. "
        "Useful after a resume or before choosing the next idea."
    )
)
def coop_feedback(run_dir: str | None = None) -> str:
    try:
        root = _run_dir(run_dir)
        feedback = read_json(f"{root}/feedback.json", {})
        return _dump({"feedback": feedback, "contract": coop_contract(root)})
    except Exception as exc:
        return _error(exc)


@mcp.tool(
    description=(
        "Search the tool dispatch index. Query with task keywords or a tool name "
        "(e.g. 'sql injection', 'nmap', 'reverse apk', 'rsa'). Returns channel, invoke "
        "pattern, host command and an example."
    )
)
def coop_tool_catalog(
    query: str = "", limit: int = 8, run_dir: str | None = None
) -> str:
    try:
        if run_dir:
            _run_dir(run_dir)
        return _dump(search_catalog(query, limit=limit))
    except Exception as exc:
        return _error(exc)


@mcp.tool(
    description=(
        "Record a free-form observation with optional evidence paths. Use for facts that "
        "do not belong to a specific idea."
    )
)
def coop_note(
    summary: str,
    idea_id: str | None = None,
    evidence_paths: list[str] | None = None,
    confidence: float | None = None,
    run_dir: str | None = None,
) -> str:
    try:
        root = _run_dir(run_dir)
        result = append_observation(
            root,
            summary=summary,
            kind="note",
            idea_id=idea_id,
            evidence_paths=evidence_paths,
            confidence=confidence,
        )
        return _dump(result)
    except Exception as exc:
        return _error(exc)


@mcp.tool(
    description=(
        "Mark the executor queue finished. Call after coop_next_idea returns done and the "
        "goal is proven or no further action is possible, then write FINAL in your reply."
    )
)
def coop_finish(reason: str = "queue_exhausted", run_dir: str | None = None) -> str:
    try:
        root = _run_dir(run_dir)
        return _dump(finish_executor(root, reason))
    except Exception as exc:
        return _error(exc)


if __name__ == "__main__":
    mcp.run(transport="stdio")
