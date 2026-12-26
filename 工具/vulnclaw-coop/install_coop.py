#!/usr/bin/env python3
"""Install or roll back the VulnClaw-side cooperative-executor adaptation.

What it changes (all with backups):
1. ``vulnclaw/agent/constraint_policy.py`` — registers the coop_* MCP tools as
   local meta tools so they are never blocked by action constraints.
2. ``vulnclaw/agent/solver.py`` — appends the active coop contract file to the
   solve system prompt (enabled by VULNCLAW_COOP_DIR or the pointer file).
3. ``~/.vulnclaw/config.yaml`` — adds the stdio MCP server ``coop``.
4. ``~/.vulnclaw/skills/coop-executor/SKILL.md`` — installs the executor skill.
5. ``vulnclaw/orchestrator.py`` — merges verified coop findings into the
   run-completion distillation artifacts (coop-merge) so coop runs precipitate
   experience cards even when the built-in session recorded no findings.
6. ``vulnclaw/cli/experience_ops.py`` — the same merge for the manual
   ``vulnclaw learn`` / REPL ``/learn`` backfill path.
7. ``vulnclaw/agent/distiller.py`` — marks coop findings as distilled after a
   successful persist pass (multi-round dedup + lesson provenance backlinks).

Run with the VulnClaw virtualenv interpreter::

    ~/.local/venvs/vulnclaw/bin/python 工具/vulnclaw-coop/install_coop.py
    ~/.local/venvs/vulnclaw/bin/python 工具/vulnclaw-coop/install_coop.py --rollback
"""

from __future__ import annotations

import argparse
import json
import py_compile
import re
import shutil
import sys
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SKILL_SRC = HERE / "skill" / "coop-executor"
POINTER = ROOT / "vulnclaw-output" / ".coop_active.json"

COOP_TOOLS = [
    "coop_mission",
    "coop_next_idea",
    "coop_update_idea",
    "coop_add_idea",
    "coop_record_finding",
    "coop_progress",
    "coop_feedback",
    "coop_tool_catalog",
    "coop_note",
    "coop_finish",
]

COOP_CONTRACT_HELPER = '''def _coop_contract() -> str:
    """Return the cooperative executor contract when a coop run is active."""
    candidates: list[Path] = []
    run_dir = os.environ.get("VULNCLAW_COOP_DIR", "").strip()
    if run_dir:
        candidates.append(Path(run_dir) / "coop_contract.md")
    pointer = os.environ.get("VULNCLAW_COOP_POINTER", "").strip()
    if pointer:
        try:
            data = json.loads(Path(pointer).read_text(encoding="utf-8"))
            if isinstance(data, dict) and data.get("run_dir"):
                candidates.append(Path(str(data["run_dir"])) / "coop_contract.md")
        except Exception:
            pass
    for path in candidates:
        try:
            if path.is_file():
                text = path.read_text(encoding="utf-8").strip()
                if text:
                    return "\\n\\n" + text
        except OSError:
            continue
    return ""


'''


def stamp() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S")


def backup_once(path: Path, tag: str = "coop") -> Path:
    """Back up path unless an identical backup already exists.

    After a pip upgrade the file content changes, so a fresh backup is created
    instead of silently reusing the previous version's backup.
    """
    content = path.read_bytes()
    existing = sorted(path.parent.glob(path.name + f".bak-{tag}-*"))
    for candidate in existing:
        try:
            if candidate.read_bytes() == content:
                return candidate
        except OSError:
            continue
    target = path.with_name(path.name + f".bak-{tag}-{stamp()}")
    suffix = 2
    while target.exists():
        target = path.with_name(path.name + f".bak-{tag}-{stamp()}-{suffix}")
        suffix += 1
    shutil.copy2(path, target)
    return target


def patch_constraint_policy(path: Path) -> tuple[bool, str]:
    text = path.read_text(encoding="utf-8")
    if "coop_mission" in text:
        return False, "already patched"
    match = re.search(r"(LOCAL_META_TOOLS\s*=\s*\{)(.*?)(\n\})", text, re.DOTALL)
    if not match:
        raise RuntimeError("LOCAL_META_TOOLS block not found")
    block = match.group(2)
    if block and not block.endswith("\n"):
        block += "\n"
    additions = "".join(f'    "{tool}",\n' for tool in COOP_TOOLS)
    new_text = (
        text[: match.start(2)] + block + additions + text[match.end(2) :]
    )
    backup_once(path)
    path.write_text(new_text, encoding="utf-8")
    return True, "registered coop_* in LOCAL_META_TOOLS"


def patch_solver(path: Path) -> tuple[bool, str]:
    text = path.read_text(encoding="utf-8")
    changed = False
    notes: list[str] = []

    if "_coop_contract" not in text:
        if "import os\n" not in text:
            anchor = "import json\nimport re\n"
            if anchor not in text:
                raise RuntimeError("solver.py import anchor not found")
            text = text.replace(
                anchor, "import json\nimport os\nimport re\nfrom pathlib import Path\n", 1
            )
            notes.append("imports")
        elif "from pathlib import Path" not in text:
            text = text.replace("import os\n", "import os\nfrom pathlib import Path\n", 1)
            notes.append("pathlib import")

        anchor = "def _system_prompt(agent: AgentContext, state: AgentState) -> str:\n"
        if anchor not in text:
            raise RuntimeError("solver.py _system_prompt anchor not found")
        text = text.replace(anchor, COOP_CONTRACT_HELPER + anchor, 1)
        notes.append("helper")
        changed = True

    if 'f"{_coop_contract()}"' not in text:
        old = '        f"Goal: {state.goal}"\n        f"{constraints}"\n    )'
        new = '        f"Goal: {state.goal}"\n        f"{constraints}"\n        f"{_coop_contract()}"\n    )'
        if old not in text:
            raise RuntimeError("solver.py system prompt return anchor not found")
        text = text.replace(old, new, 1)
        notes.append("prompt")
        changed = True

    if changed:
        backup_once(path)
        path.write_text(text, encoding="utf-8")
        return True, "patched " + ", ".join(notes)
    return False, "already patched"


COOP_MERGE_BLOCK = '''        # coop-merge-v3: verified findings recorded via coop_record_finding live
        # in the coop state layer, not the built-in session. Merge the ones
        # belonging to THIS run (name-derived or VULNCLAW_COOP_DIR, never the
        # pointer) so coop runs precipitate experience cards without cross-run
        # contamination. Already-distilled findings are skipped (M2); refuted
        # and blocked ideas become failed paths so deadend lessons can form.
        # Diagnostic-only: never break run completion.
        try:
            import sys as _coop_sys

            _coop_dir = __COOP_DIR__
            if _coop_dir not in _coop_sys.path:
                _coop_sys.path.append(_coop_dir)
            from coop_state import coop_failed_paths, verified_findings_for_distillation

            _seen_ids = {
                str(f.get("finding_id") or f.get("id") or "")
                for f in artifacts.verified_findings
            }
            _seen_content = {
                (
                    str(f.get("title") or "").casefold(),
                    str(f.get("endpoint") or "").casefold(),
                )
                for f in artifacts.verified_findings
            }
            _merged = list(artifacts.verified_findings)
            for _finding in verified_findings_for_distillation(
                run_name=run_context.run_name
            ):
                _fid = str(_finding.get("finding_id") or "")
                _key = (
                    str(_finding.get("title") or "").casefold(),
                    str(_finding.get("endpoint") or "").casefold(),
                )
                if (
                    _fid
                    and _fid not in _seen_ids
                    and (_key == ("", "") or _key not in _seen_content)
                ):
                    _merged.append(_finding)
                    _seen_ids.add(_fid)
                    _seen_content.add(_key)
            _paths = list(artifacts.reasoning_paths)
            _seen_names = {
                str(p.get("name") or p.get("path") or "")
                for p in _paths
                if isinstance(p, dict)
            }
            for _path in coop_failed_paths(run_name=run_context.run_name):
                if _path["name"] not in _seen_names:
                    _paths.append(_path)
                    _seen_names.add(_path["name"])
            artifacts = artifacts.model_copy(
                update={"verified_findings": _merged, "reasoning_paths": _paths}
            )
        except Exception as _coop_exc:
            try:
                import logging as _coop_logging

                _coop_logging.getLogger(__name__).debug(
                    "coop merge failed", exc_info=True
                )
                run_context.append_event(
                    "distillation_coop_merge_failed",
                    {"error": type(_coop_exc).__name__},
                )
            except Exception:
                pass
'''

COOP_DISTILL_MARK_BLOCK = '''    # coop-distill-mark: record distilled coop findings so later rounds skip
    # unchanged evidence (M2) and lessons stay traceable to coop findings.json.
    # Diagnostic-only: never break distillation.
    try:
        import sys as _coop_sys

        _coop_dir = __COOP_DIR__
        if _coop_dir not in _coop_sys.path:
            _coop_sys.path.append(_coop_dir)
        from coop_state import mark_findings_distilled

        mark_findings_distilled(
            artifacts.run_id,
            artifacts.verified_findings,
            [lesson.id for lesson in written],
        )
    except Exception:
        pass
'''

MERGE_ANCHOR = (
    "            feedback=feedback_for_distillation(run_context.run_dir),\n"
    "        )\n"
)


def _patch_merge_block(path: Path, tail: str) -> tuple[bool, str]:
    """Inject (or upgrade) the coop-merge block before ``tail`` at the anchor."""
    text = path.read_text(encoding="utf-8")
    expected_dir = json.dumps(str(HERE))
    if "coop-merge-v3" in text:
        # Self-heal a stale workspace path; never back up patched content.
        match = re.search(r"(            _coop_dir = )([^\n]+)\n", text)
        if match and match.group(2) != expected_dir:
            text = text[: match.start(2)] + expected_dir + text[match.end(2) :]
            path.write_text(text, encoding="utf-8")
            return True, "updated coop dir path"
        return False, "already patched"
    if MERGE_ANCHOR not in text or tail not in text:
        raise RuntimeError(f"{path.name} distillation anchor not found")
    block = COOP_MERGE_BLOCK.replace("__COOP_DIR__", expected_dir)
    upgrading = "coop-merge" in text
    if upgrading:
        # Replace the v1 block in one pass; pristine backup already exists.
        pattern = re.escape(MERGE_ANCHOR) + r".*?" + re.escape(tail)
        new_text = re.sub(
            pattern,
            lambda _m: MERGE_ANCHOR + block + tail,
            text,
            count=1,
            flags=re.DOTALL,
        )
        if new_text == text:
            raise RuntimeError(f"{path.name} upgrade pattern did not match")
        text = new_text
    else:
        full_anchor = MERGE_ANCHOR + tail
        if full_anchor not in text:
            raise RuntimeError(f"{path.name} distillation anchor not adjacent")
        text = text.replace(full_anchor, MERGE_ANCHOR + block + tail, 1)
        backup_once(path)
    path.write_text(text, encoding="utf-8")
    return True, (
        "upgraded coop-merge block"
        if upgrading
        else "merged coop findings into distillation artifacts"
    )


def patch_orchestrator(path: Path) -> tuple[bool, str]:
    return _patch_merge_block(path, "        schedule_run_distillation(\n")


def patch_experience_ops(path: Path) -> tuple[bool, str]:
    return _patch_merge_block(path, "        lessons = persist_distilled_lessons(\n")


def patch_distiller(path: Path) -> tuple[bool, str]:
    """Mark coop findings as distilled after a successful persist pass (M2)."""
    text = path.read_text(encoding="utf-8")
    expected_dir = json.dumps(str(HERE))
    if "coop-distill-mark" in text:
        match = re.search(r"(        _coop_dir = )([^\n]+)\n", text)
        if match and match.group(2) != expected_dir:
            text = text[: match.start(2)] + expected_dir + text[match.end(2) :]
            path.write_text(text, encoding="utf-8")
            return True, "updated coop dir path"
        return False, "already patched"
    anchor = "    return written\n"
    if anchor not in text:
        raise RuntimeError("distiller.py persist anchor not found")
    block = COOP_DISTILL_MARK_BLOCK.replace("__COOP_DIR__", expected_dir)
    text = text.replace(anchor, block + anchor, 1)
    backup_once(path)
    path.write_text(text, encoding="utf-8")
    return True, "added coop distillation marker"


def patch_config(path: Path) -> tuple[bool, str]:
    text = path.read_text(encoding="utf-8")
    python_bin = Path(sys.executable)
    server_script = (HERE / "coop_mcp.py").resolve()
    command = json.dumps(str(python_bin), ensure_ascii=False)
    script = json.dumps(str(server_script), ensure_ascii=False)
    pointer = json.dumps(str(POINTER), ensure_ascii=False)
    if re.search(r"^    coop:\s*$", text, re.MULTILINE):
        # Self-heal stale interpreter / script / pointer paths (e.g. after a
        # workspace migration or an earlier install from another directory).
        updates: list[str] = []
        for pattern, replacement, label in (
            (r"(^    coop:\n(?:.*\n)*?        command: )([^\n]+)\n", command, "command"),
            (r"(^    coop:\n(?:.*\n)*?          - )([^\n]+)\n", script, "args"),
            (
                r"(^    coop:\n(?:.*\n)*?          VULNCLAW_COOP_POINTER: )([^\n]+)\n",
                pointer,
                "pointer",
            ),
        ):
            match = re.search(pattern, text, re.MULTILINE)
            if match and match.group(2).strip() != replacement:
                text = text[: match.start(2)] + replacement + text[match.end(2) :]
                updates.append(label)
        if updates:
            # Self-heal only rewrites paths inside an already-patched config;
            # backing it up would pollute the pristine rollback baseline.
            path.write_text(text, encoding="utf-8")
            return True, "updated coop MCP " + "/".join(updates)
        return False, "coop server already configured"
    anchor = "mcp:\n  servers:\n"
    if anchor not in text:
        raise RuntimeError("config.yaml mcp.servers anchor not found")
    block = (
        "    coop:\n"
        "      description: Cooperative control plane for the Claude <-> VulnClaw loop (coop_* tools)\n"
        "      enabled: true\n"
        "      name: coop\n"
        "      priority: 0\n"
        "      transport:\n"
        f"        args:\n          - {script}\n"
        f"        command: {command}\n"
        "        env:\n"
        f"          VULNCLAW_COOP_POINTER: {pointer}\n"
        "        startup_timeout: 30000\n"
        "        tool_timeout: 300000\n"
        "        type: stdio\n"
        "        url: null\n"
    )
    backup_once(path)
    path.write_text(text.replace(anchor, anchor + block, 1), encoding="utf-8")
    return True, "added coop MCP server"


def install_skill() -> tuple[bool, str]:
    target = Path.home() / ".vulnclaw" / "skills" / "coop-executor"
    source_text = (SKILL_SRC / "SKILL.md").read_text(encoding="utf-8")
    target_file = target / "SKILL.md"
    if target_file.is_file() and target_file.read_text(encoding="utf-8") == source_text:
        return False, "skill already up to date"
    if target.exists():
        backup = target.with_name(f"coop-executor.bak-coop-{stamp()}")
        shutil.copytree(target, backup)
    target.mkdir(parents=True, exist_ok=True)
    shutil.copy2(SKILL_SRC / "SKILL.md", target_file)
    return True, str(target_file)


def _adapter_callable() -> bool:
    """Smoke-check the workspace adapter is importable and returns a list."""
    try:
        if str(HERE) not in sys.path:
            sys.path.insert(0, str(HERE))
        import coop_state

        return isinstance(
            coop_state.verified_findings_for_distillation(run_name="__verify_none__"),
            list,
        )
    except Exception:
        return False


def verify(sp: Path) -> dict:
    import vulnclaw.config.settings as settings
    from vulnclaw.agent import constraint_policy, solver

    config = settings.load_config()
    coop_server = config.mcp.servers.get("coop")
    results = {
        "solver_helper": hasattr(solver, "_coop_contract"),
        "constraint_tools": all(
            tool in constraint_policy.LOCAL_META_TOOLS for tool in COOP_TOOLS
        ),
        "config_server": bool(coop_server and coop_server.enabled),
        "config_command": coop_server.transport.command if coop_server else None,
        "config_args": coop_server.transport.args if coop_server else None,
        "config_pointer": (
            (coop_server.transport.env or {}).get("VULNCLAW_COOP_POINTER")
            if coop_server
            else None
        ),
        "skill_file": (Path.home() / ".vulnclaw" / "skills" / "coop-executor" / "SKILL.md").is_file(),
        "orchestrator_merge": "coop-merge"
        in (sp / "vulnclaw" / "orchestrator.py").read_text(encoding="utf-8"),
        "experience_ops_merge": "coop-merge"
        in (sp / "vulnclaw" / "cli" / "experience_ops.py").read_text(encoding="utf-8"),
        "distiller_mark": "coop-distill-mark"
        in (sp / "vulnclaw" / "agent" / "distiller.py").read_text(encoding="utf-8"),
        "adapter_callable": _adapter_callable(),
        "package": str(sp),
    }
    return results


def rollback(sp: Path, home: Path | None = None) -> dict:
    """恢复每个文件最近一次安装前的备份（字典序最大 = 时间最新）。

    多次安装/升级后，最旧备份对应早期版本，恢复它会与已升级的其他组件不匹配。
    仅恢复仍含补丁标记的文件：pip 升级后补丁已不在，拒绝降级。
    ``home`` 参数化用户目录，沙箱/测试调用不会触碰真实 ``~/.vulnclaw``。
    """
    base = Path(home) if home else Path.home()
    restored = []
    skipped = []
    markers = {
        "agent/solver.py": "_coop_contract",
        "agent/constraint_policy.py": "coop_mission",
        "orchestrator.py": "coop-merge",
        "cli/experience_ops.py": "coop-merge",
        "agent/distiller.py": "coop-distill-mark",
    }
    for rel, marker in markers.items():
        path = sp / "vulnclaw" / rel
        if not path.is_file():
            continue
        if marker not in path.read_text(encoding="utf-8"):
            skipped.append(f"{path} (patch absent; upgraded?)")
            continue
        backups = sorted(path.parent.glob(path.name + ".bak-coop-*"))
        if backups:
            shutil.copy2(backups[-1], path)
            restored.append(str(path))
    config = base / ".vulnclaw" / "config.yaml"
    config_text = config.read_text(encoding="utf-8") if config.is_file() else ""
    if re.search(r"^    coop:\s*$", config_text, re.MULTILINE):
        backups = sorted(config.parent.glob("config.yaml.bak-coop-*"))
        if backups:
            shutil.copy2(backups[-1], config)
            restored.append(str(config))
    elif config.is_file():
        skipped.append(f"{config} (coop server absent)")
    skills_dir = base / ".vulnclaw" / "skills"
    skill = skills_dir / "coop-executor"
    skill_baks = sorted(skills_dir.glob("coop-executor.bak-coop-*"))
    current_skill = skill / "SKILL.md"
    known = {(SKILL_SRC / "SKILL.md").read_text(encoding="utf-8")}
    for bak in skill_baks:
        candidate = bak / "SKILL.md"
        if candidate.is_file():
            known.add(candidate.read_text(encoding="utf-8"))
    if current_skill.is_file() and current_skill.read_text(encoding="utf-8") in known:
        if skill_baks:
            shutil.rmtree(skill)
            shutil.copytree(skill_baks[-1], skill)
            restored.append(str(skill))
        else:
            shutil.rmtree(skill)
            restored.append(f"removed {skill}")
    elif skill.exists():
        skipped.append(f"{skill} (modified; not a known coop install)")
    return {"restored": restored, "skipped": skipped}


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--rollback", action="store_true")
    args = parser.parse_args(argv)

    import vulnclaw

    sp = Path(vulnclaw.__file__).resolve().parent.parent
    if args.rollback:
        print(json.dumps(rollback(sp), ensure_ascii=False, indent=2))
        return 0

    solver_path = sp / "vulnclaw" / "agent" / "solver.py"
    policy_path = sp / "vulnclaw" / "agent" / "constraint_policy.py"
    orch_path = sp / "vulnclaw" / "orchestrator.py"
    ops_path = sp / "vulnclaw" / "cli" / "experience_ops.py"
    distiller_path = sp / "vulnclaw" / "agent" / "distiller.py"
    config_path = Path.home() / ".vulnclaw" / "config.yaml"

    results = {}
    results["constraint_policy"] = patch_constraint_policy(policy_path)
    results["solver"] = patch_solver(solver_path)
    results["orchestrator"] = patch_orchestrator(orch_path)
    results["experience_ops"] = patch_experience_ops(ops_path)
    results["distiller"] = patch_distiller(distiller_path)
    results["config"] = patch_config(config_path)
    results["skill"] = install_skill()

    for path in (solver_path, policy_path, orch_path, ops_path, distiller_path):
        py_compile.compile(str(path), doraise=True)

    verification = verify(sp)
    print(
        json.dumps(
            {"changes": results, "verify": verification},
            ensure_ascii=False,
            indent=2,
        )
    )
    ok = (
        verification["solver_helper"]
        and verification["constraint_tools"]
        and verification["config_server"]
        and verification["skill_file"]
        and verification["orchestrator_merge"]
        and verification["experience_ops_merge"]
        and verification["distiller_mark"]
        and verification["adapter_callable"]
    )
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
