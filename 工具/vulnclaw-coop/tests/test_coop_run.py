import argparse
import json
import importlib.machinery
import importlib.util
import os
import stat
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
ORCHESTRATOR = HERE / "coop-run"
ROOT = HERE.parents[1]


FAKE_EXECUTOR_TEMPLATE = """#!/usr/bin/env python3
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, "__COOP_DIR__")
import coop_state as cs

argv = sys.argv[1:]
target = argv[0] if argv else ""


def opt(name, default=None):
    if name in argv:
        index = argv.index(name)
        return argv[index + 1] if index + 1 < len(argv) else default
    return default


name = opt("--name", "fake-run")
run_dir = Path(os.environ["VULNCLAW_COOP_DIR"])
claim = cs.claim_next_idea(run_dir)
if not claim.get("done"):
    idea = claim["idea"]
    evidence = run_dir / "evidence" / (idea["id"] + ".txt")
    evidence.write_text("GET /calc?num=1%3Bcat /flag -> FLAG{unit_test}\\n", encoding="utf-8")
    if __MULTI__ and idea["id"] == "idea-001":
        cs.update_idea(
            run_dir,
            idea_id=idea["id"],
            status="refuted",
            result_summary="first branch did not trigger",
        )
        cs.add_idea(
            run_dir,
            title="follow-up branch",
            hypothesis="an encoded variant may trigger",
            approach="retry with a different encoding",
            tool_hints=["fetch"],
            success_signals=["flag"],
            priority=1,
            parent_id=idea["id"],
            target=target,
            created_by="vulnclaw",
        )
    else:
        cs.update_idea(
            run_dir,
            idea_id=idea["id"],
            status="confirmed",
            result_summary="simulated confirmation",
            evidence_paths=[str(evidence)],
        )
        cs.record_finding(
            run_dir,
            title="simulated command injection",
            severity="high",
            vuln_type="command_injection",
            evidence="FLAG{unit_test} via /calc?num=1;cat /flag",
            verified=True,
            endpoint=target,
            reproduction_steps=["GET /calc?num=1;cat /flag"],
            idea_id=idea["id"],
            evidence_paths=[str(evidence)],
        )
cs.finish_executor(run_dir, "simulated executor finished")

findings = cs.list_findings(run_dir)
summary = {
    "ok": True,
    "vulnclaw_exit": 0,
    "timed_out": False,
    "duration_sec": 0.1,
    "findings": {
        "verified": len([f for f in findings if f.get("verified")]),
        "candidates": len([f for f in findings if not f.get("verified")]),
        "total": len(findings),
    },
    "facts": [{"source": "fake", "confidence": 1.0, "value": "simulated evidence"}],
    "tool_calls": [{"tool": "fetch", "status": 200, "summary": "fake tool call"}],
    "final_answer": "FINAL: simulated result FLAG{unit_test}",
    "constraint_violations": [],
}
out_dir = run_dir.parent / name
out_dir.mkdir(parents=True, exist_ok=True)
(out_dir / "run_summary.json").write_text(
    json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
)
(out_dir / "run_summary.md").write_text("# fake summary\\n", encoding="utf-8")
print(json.dumps(summary, ensure_ascii=False))
"""


FAKE_CLAUDE_TEMPLATE = """#!/usr/bin/env python3
import json
import sys

argv = sys.argv
system = argv[argv.index("--system-prompt") + 1] if "--system-prompt" in argv else ""
prompt = sys.stdin.read()

if "规划脑" in system:
    structured = {
        "task_understanding": "在本地练习服务上确认命令注入并读取 flag",
        "success_criteria": ["读取 FLAG 文件并给出 flag", "记录可复现证据"],
        "stop_conditions": ["成功标准已满足", "达到最大轮次"],
        "ideas": [
            {
                "title": "检查计算器端点并做基线对照",
                "hypothesis": "num 参数会被拼接进 shell 命令",
                "approach": "先发送 1+1 基线，再发送分号分隔的读取命令",
                "tool_hints": ["fetch", "http_probe_batch"],
                "target": "http://127.0.0.1:18091/",
                "path": "/calc",
                "method": "GET",
                "params": {"num": "1+1"},
                "success_signals": ["响应出现命令输出", "出现 flag"],
                "priority": 1,
                "risk": "low",
            }
        ],
    }
else:
    structured = {
        "assessment": "执行器记录了带证据的命令注入 finding，flag 已出现。",
        "confirmed_facts": ["FLAG{unit_test} 来自 /calc 的命令输出"],
        "rejected_claims": [],
        "idea_judgements": [
            {"idea_id": "idea-001", "verdict": "confirmed", "reason": "evidence contains flag"}
        ],
        "new_ideas": [],
        "goal_achieved": True,
        "continue_round": False,
        "stop_reason": "goal achieved with evidence",
        "next_brief": "无需下一轮，输出最终报告。",
    }

print(
    json.dumps(
        {
            "type": "result",
            "subtype": "success",
            "is_error": False,
            "result": json.dumps(structured, ensure_ascii=False),
            "structured_output": structured,
            "session_id": "fake-claude",
            "total_cost_usd": 0.0,
            "duration_ms": 1,
            "modelUsage": {"fake-model": {"inputTokens": 1}},
        },
        ensure_ascii=False,
    )
)
"""


def _write_script(path: Path, content: str) -> Path:
    path.write_text(content, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


def _make_executor(tmp_path: Path, *, multi: bool = False) -> Path:
    content = (
        FAKE_EXECUTOR_TEMPLATE.replace("__COOP_DIR__", str(HERE))
        .replace("__MULTI__", "True" if multi else "False")
    )
    return _write_script(tmp_path / "fake_executor.py", content)


def _run_orchestrator(tmp_path: Path, *, planner: str, judge: str, executor: Path, extra=None):
    runs_dir = tmp_path / "runs"
    command = [
        sys.executable,
        str(ORCHESTRATOR),
        "http://127.0.0.1:18091/",
        "--goal",
        "读取 FLAG 文件并给出 flag",
        "--task",
        "本地练习服务命令注入验证",
        "--name",
        "unit-run",
        "--planner",
        planner,
        "--judge",
        judge,
        "--executor",
        str(executor),
        "--runs-dir",
        str(runs_dir),
        "--max-rounds",
        "2",
        "--max-steps",
        "3",
        "--timeout",
        "30",
    ]
    if extra:
        command += extra
    proc = subprocess.run(
        command,
        cwd=str(ROOT),
        text=True,
        capture_output=True,
        timeout=120,
    )
    return proc, runs_dir / "unit-run"


def test_loop_with_heuristic_agents(tmp_path):
    executor = _make_executor(tmp_path)
    proc, run_dir = _run_orchestrator(
        tmp_path, planner="heuristic", judge="heuristic", executor=executor
    )
    assert proc.returncode == 0, proc.stderr
    report = json.loads((run_dir / "final_report.json").read_text(encoding="utf-8"))
    assert report["status"] == "goal_achieved"
    assert report["goal_achieved"] is True
    assert len(report["findings"]["verified"]) == 1
    assert "FLAG{unit_test}" in report["flags"]
    assert (run_dir / "final_report.md").is_file()
    assert (run_dir / "rounds" / "round-01" / "run_summary.json").is_file()
    assert json.loads((run_dir / "state.json").read_text(encoding="utf-8"))["round"] == 1


def test_loop_with_fake_claude(tmp_path):
    executor = _make_executor(tmp_path)
    fake_claude = _write_script(tmp_path / "fake_claude.py", FAKE_CLAUDE_TEMPLATE)
    proc, run_dir = _run_orchestrator(
        tmp_path,
        planner="claude",
        judge="claude",
        executor=executor,
        extra=["--claude-bin", str(fake_claude)],
    )
    assert proc.returncode == 0, proc.stderr
    report = json.loads((run_dir / "final_report.json").read_text(encoding="utf-8"))
    assert report["backends"]["planner"] == "claude"
    assert report["backends"]["judge"] == "claude"
    assert report["goal_achieved"] is True
    assert "FLAG{unit_test}" in report["flags"]
    planner_output = json.loads((run_dir / "planner_output.json").read_text(encoding="utf-8"))
    assert planner_output["meta"]["backend"] == "claude"
    judge_output = json.loads(
        (run_dir / "rounds" / "round-01" / "judge_output.json").read_text(encoding="utf-8")
    )
    assert judge_output["meta"]["backend"] == "claude"


def test_multi_round_resets_executor_and_processes_child_idea(tmp_path):
    executor = _make_executor(tmp_path, multi=True)
    proc, run_dir = _run_orchestrator(
        tmp_path, planner="heuristic", judge="heuristic", executor=executor
    )
    assert proc.returncode == 0, proc.stderr
    report = json.loads((run_dir / "final_report.json").read_text(encoding="utf-8"))
    assert report["rounds_completed"] == 2
    assert report["goal_achieved"] is True
    ideas = {item["id"]: item for item in report["ideas"]}
    assert ideas["idea-001"]["status"] == "refuted"
    children = [
        item
        for item in report["ideas"]
        if item.get("parent_id") == "idea-001" and item.get("created_by") == "vulnclaw"
    ]
    assert len(children) == 1
    assert children[0]["status"] == "confirmed"


def test_fallback_visibility_and_state_error(tmp_path):
    executor = _make_executor(tmp_path)
    bad_claude = _write_script(
        tmp_path / "bad_claude.py",
        "#!/usr/bin/env python3\nimport sys\nsys.stderr.write('gateway down\\n')\nsys.exit(1)\n",
    )
    proc, run_dir = _run_orchestrator(
        tmp_path,
        planner="claude",
        judge="claude",
        executor=executor,
        extra=["--claude-bin", str(bad_claude)],
    )
    assert proc.returncode == 0, proc.stderr
    assert "降级 heuristic" in proc.stderr
    state = json.loads((run_dir / "state.json").read_text(encoding="utf-8"))
    assert state["planner_backend"] == "heuristic-fallback"
    assert state["judge_backend"] == "heuristic-fallback"
    assert state.get("planner_error")
    assert state.get("judge_error")
    report = json.loads((run_dir / "final_report.json").read_text(encoding="utf-8"))
    assert report["goal_achieved"] is True
    assert report["verified_flags"] == ["FLAG{unit_test}"]


def test_resume_goal_achieved_is_report_only(tmp_path):
    executor = _make_executor(tmp_path)
    proc, run_dir = _run_orchestrator(
        tmp_path, planner="heuristic", judge="heuristic", executor=executor
    )
    assert proc.returncode == 0, proc.stderr
    rounds_before = json.loads((run_dir / "state.json").read_text(encoding="utf-8"))["round"]
    proc2, _ = _run_orchestrator(
        tmp_path,
        planner="heuristic",
        judge="heuristic",
        executor=executor,
        extra=["--resume"],
    )
    assert proc2.returncode == 0, proc2.stderr
    assert "rebuilding report only" in proc2.stderr
    state = json.loads((run_dir / "state.json").read_text(encoding="utf-8"))
    assert state["status"] == "goal_achieved"
    assert state["round"] == rounds_before


def test_report_only_missing_run_has_no_side_effects(tmp_path):
    runs_dir = tmp_path / "runs"
    command = [
        sys.executable,
        str(ORCHESTRATOR),
        "http://127.0.0.1:18091/",
        "--report-only",
        "--name",
        "ghost",
        "--runs-dir",
        str(runs_dir),
    ]
    proc = subprocess.run(command, cwd=str(ROOT), text=True, capture_output=True, timeout=60)
    assert proc.returncode == 1
    assert not (runs_dir / "ghost").exists()


def test_pointer_guard_refuses_second_live_run(tmp_path):
    runs_dir = tmp_path / "runs"
    other = runs_dir / "other-run"
    other.mkdir(parents=True)
    (other / "state.json").write_text(json.dumps({"status": "running"}), encoding="utf-8")
    (runs_dir / ".coop_active.json").write_text(
        json.dumps({"run_dir": str(other), "run_id": "other-run", "pid": os.getpid()}),
        encoding="utf-8",
    )
    executor = _make_executor(tmp_path)
    proc, run_dir = _run_orchestrator(
        tmp_path, planner="heuristic", judge="heuristic", executor=executor
    )
    assert proc.returncode == 2
    assert "still running" in proc.stderr
    assert not (run_dir / "mission.json").exists()
    # --force 接管后正常执行
    proc2, _ = _run_orchestrator(
        tmp_path,
        planner="heuristic",
        judge="heuristic",
        executor=executor,
        extra=["--force"],
    )
    assert proc2.returncode == 0, proc2.stderr
    assert "forced takeover" in proc2.stderr


def _load_coop_run_module():
    loader = importlib.machinery.SourceFileLoader("coop_run_mod", str(ORCHESTRATOR))
    spec = importlib.util.spec_from_loader("coop_run_mod", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def test_extract_flags_handles_escaped_evidence():
    mod = _load_coop_run_module()
    assert mod.extract_flags(["body=`1\\nFLAG{abc_123}`"]) == ["FLAG{abc_123}"]
    assert mod.extract_flags(["no flag here"]) == []


def test_extract_flags_recognizes_lowercase_brand_prefixes():
    mod = _load_coop_run_module()
    # 回归：dasctf{ 等小写品牌前缀曾被闸门漏掉（假阴性）
    assert mod.extract_flags(["flag=dasctf{lower_case_prefix_works}"]) == [
        "dasctf{lower_case_prefix_works}"
    ]
    assert mod.extract_flags(["moectf{abc_123}", "nssctf{xyz_789}"]) == [
        "moectf{abc_123}",
        "nssctf{xyz_789}",
    ]
    assert mod.extract_flags(["flag{lower_case}"]) == ["flag{lower_case}"]
    assert mod.extract_flags(["CTF2{upper_case}"]) == ["CTF2{upper_case}"]
    # 数字粘连不算（前缀须字母开头，lookbehind 阻止从词中起匹）；
    # 字母开头的整词会作为前缀匹配，与旧版大写行为一致
    assert mod.extract_flags(["123dasctf{abcdef}"]) == []
    assert mod.extract_flags(["xnotdasctf{abcdef}"]) == ["xnotdasctf{abcdef}"]


def test_heuristic_judge_uses_evidence_file_grounding(tmp_path):
    mod = _load_coop_run_module()
    sys.path.insert(0, str(HERE))
    import coop_state as cs

    run = cs.ensure_run_dir(tmp_path / "run")
    mission = {
        "target": "http://127.0.0.1:18091/",
        "goal": "读取 flag 文件并给出 flag",
    }
    cs.write_mission(run, mission)
    evidence = run / "evidence" / "flag.txt"
    evidence.write_text("1\nFLAG{file_grounding}\n", encoding="utf-8")
    cs.record_finding(
        run,
        title="cmd inj",
        evidence="command output captured in evidence file",
        verified=True,
        evidence_paths=[str(evidence)],
    )
    judgement = mod.heuristic_judge(
        mission,
        round_num=1,
        ideas=[],
        findings=cs.list_findings(run),
        observations=[],
        summary={},
        run_dir=run,
    )
    assert judgement["goal_achieved"] is True
    assert judgement["continue_round"] is False


def test_session_planner_loads_ideas_file(tmp_path):
    executor = _make_executor(tmp_path)
    ideas_file = tmp_path / "ideas.json"
    ideas_file.write_text(
        json.dumps(
            {
                "task_understanding": "session agent already analyzed the target",
                "success_criteria": ["读取 FLAG 文件并给出 flag"],
                "ideas": [
                    {
                        "title": "session-authored crypto attack",
                        "hypothesis": "Coppersmith unknown-divisor recovers the small root",
                        "approach": "run small_roots with explicit epsilon",
                        "tool_hints": ["sage-repl"],
                        "priority": 1,
                    }
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    proc, run_dir = _run_orchestrator(
        tmp_path,
        planner="session",
        judge="heuristic",
        executor=executor,
        extra=["--ideas-file", str(ideas_file)],
    )
    assert proc.returncode == 0, proc.stderr
    assert "planner=session" in proc.stderr
    state = json.loads((run_dir / "state.json").read_text(encoding="utf-8"))
    assert state["planner_backend"] == "session"
    assert not state.get("planner_error")
    ideas = json.loads((run_dir / "ideas.json").read_text(encoding="utf-8"))["ideas"]
    assert any(i["title"] == "session-authored crypto attack" for i in ideas)
    assert not any(i["title"].startswith("入口侦察") for i in ideas)
    report = json.loads((run_dir / "final_report.json").read_text(encoding="utf-8"))
    assert report["goal_achieved"] is True
    meta = json.loads((run_dir / "planner_output.json").read_text(encoding="utf-8"))["meta"]
    assert meta["backend"] == "session"
    assert meta["source"] == str(ideas_file)


def test_session_planner_accepts_bare_idea_list(tmp_path):
    executor = _make_executor(tmp_path)
    ideas_file = tmp_path / "ideas.json"
    ideas_file.write_text(
        json.dumps([{"title": "bare-list idea", "hypothesis": "h", "approach": "a"}]),
        encoding="utf-8",
    )
    proc, run_dir = _run_orchestrator(
        tmp_path,
        planner="session",
        judge="heuristic",
        executor=executor,
        extra=["--ideas-file", str(ideas_file)],
    )
    assert proc.returncode == 0, proc.stderr
    ideas = json.loads((run_dir / "ideas.json").read_text(encoding="utf-8"))["ideas"]
    assert any(i["title"] == "bare-list idea" for i in ideas)


def test_session_planner_requires_ideas_file(tmp_path):
    executor = _make_executor(tmp_path)
    proc, _ = _run_orchestrator(
        tmp_path, planner="session", judge="heuristic", executor=executor
    )
    assert proc.returncode == 2
    assert "--ideas-file" in proc.stderr


def test_session_planner_bad_file_fails_without_fallback(tmp_path):
    executor = _make_executor(tmp_path)
    proc, run_dir = _run_orchestrator(
        tmp_path,
        planner="session",
        judge="heuristic",
        executor=executor,
        extra=["--ideas-file", str(tmp_path / "missing.json")],
    )
    assert proc.returncode == 1
    assert "降级 heuristic" not in proc.stderr
    state = json.loads((run_dir / "state.json").read_text(encoding="utf-8"))
    assert state["status"] == "error"
    assert state["planner_backend"] == "error"


def test_session_plan_unit_defaults_and_validation(tmp_path):
    mod = _load_coop_run_module()
    args = argparse.Namespace(ideas_file=str(tmp_path / "ideas.json"))
    mission = {"goal": "recover the flag", "task": "crypto task"}
    (tmp_path / "ideas.json").write_text(
        json.dumps({"ideas": [{"title": "t1"}]}), encoding="utf-8"
    )
    plan, meta = mod.session_plan(args, mission)
    assert meta["backend"] == "session"
    assert plan["success_criteria"] == ["recover the flag"]
    assert plan["task_understanding"] == "crypto task"
    assert plan["stop_conditions"]
    (tmp_path / "ideas.json").write_text(json.dumps({"ideas": []}), encoding="utf-8")
    try:
        mod.session_plan(args, mission)
        raise AssertionError("empty ideas must raise")
    except mod.ClaudeCallError:
        pass
