#!/usr/bin/env python3
"""按工具调用次数触发状态摘要：已确认事实 / 未决假设 / 下一步。

借 CAI 状态摘要 hook 设计（思路非代码）。摘要只索引，原始记录仍归档。仅标准库。
"""
from __future__ import annotations

import argparse
import dataclasses
import json
from dataclasses import asdict, dataclass, field
from pathlib import Path


HYPOTHESIS_STATUSES = (
    "open",
    "investigating",
    "blocked",
    "contradicted",
    "resolved",
    "withdrawn",
)


@dataclass(frozen=True)
class State:
    facts: list[str] = field(default_factory=list)
    # hypotheses 可以是字符串，也可以是 {"text": "...", "status": "open|...", "evidence": "..."}
    hypotheses: list = field(default_factory=list)
    next_steps: list[str] = field(default_factory=list)
    tool_calls: int = 0


def _hypothesis_line(item) -> str:
    """未决假设一行：字符串原样输出；dict 带状态（open/investigating/...）。"""
    if isinstance(item, dict):
        status = str(item.get("status") or "open")
        text = str(item.get("text") or item.get("question") or "").strip()
        evidence = str(item.get("evidence") or "").strip()
        line = f"- [{status}] {text}"
        if evidence:
            line += f"（{evidence}）"
        return line
    return f"- {item}"


def _section(title: str, items: list, renderer=None) -> str:
    render = renderer or (lambda i: f"- {i}")
    body = "\n".join(render(i) for i in items) if items else "（暂无）"
    return f"## {title}\n\n{body}\n"


def render_markdown(state: State) -> str:
    """渲染三栏状态摘要（空栏显示"（暂无）"）。"""
    return (
        f"# 会话状态（tool_calls={state.tool_calls}）\n\n"
        + _section("已确认事实", state.facts)
        + "\n"
        + _section("未决假设", state.hypotheses, _hypothesis_line)
        + "\n"
        + _section("下一步", state.next_steps)
    )


def should_summarize(tool_calls: int, n: int = 30) -> bool:
    """每 N 次工具调用触发一次（tool_calls>0 且整除 N）。n 必须 ≥1。"""
    if n < 1:
        raise ValueError("n must be >= 1")
    return tool_calls > 0 and tool_calls % n == 0


def load(path: Path) -> State:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return State(**data)


def save(state: State, path: Path) -> None:
    Path(path).write_text(
        json.dumps(asdict(state), ensure_ascii=False, indent=2), encoding="utf-8"
    )


def _positive_int(value: str) -> int:
    iv = int(value)
    if iv < 1:
        raise argparse.ArgumentTypeError("must be >= 1")
    return iv


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="三栏状态摘要 + 调用计数触发")
    parser.add_argument("state_json", help="状态 JSON 文件（不存在则初始化为空状态）")
    parser.add_argument("--out", default=None, help="输出 STATE.md 路径（缺省打印到 stdout）")
    parser.add_argument("--n", type=_positive_int, default=30, help="触发间隔（默认 30，须 ≥1）")
    parser.add_argument("--tick", action="store_true", help="工具调用计数 +1 并回写")
    args = parser.parse_args(argv)

    state_path = Path(args.state_json)
    state = load(state_path) if state_path.exists() else State()
    if args.tick:
        state = dataclasses.replace(state, tool_calls=state.tool_calls + 1)
        save(state, state_path)

    trigger = should_summarize(state.tool_calls, args.n)
    md = render_markdown(state)
    if args.out:
        Path(args.out).write_text(md, encoding="utf-8")
    print(f"tool_calls={state.tool_calls} summarize={trigger}")
    if not args.out:
        print(md)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
