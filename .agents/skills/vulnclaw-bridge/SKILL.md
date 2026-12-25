---
name: vulnclaw-bridge
description: 把动手执行交给 VulnClaw 的标准流程：写任务书、调用 vulnclaw-run 桥接器、读取 JSON 摘要、复核证据并决定下一步。用于本地练习实例、*.env.ctf2.wetolink.com 动态靶场或用户指定目标的 HTTP、网络、代码级验证；需要多步探测、端点枚举、参数行为验证、源码线索核查或复现取证时使用。
---

# vulnclaw-bridge

## 分工

- **主智能体（Antigravity / Claude Code 等）**：读题、拆目标、提出假设、写任务书、审查结果、决定下一步、写报告。
- **VulnClaw**：执行命令、调用工作区工具、保存证据并生成运行摘要（工具清单由桥接器注入）。

## 调用

```bash
./工具/vulnclaw-bridge/vulnclaw-run TARGET \
  --mode recon|scan|full \
  --scope web|full \
  --task "任务书" \
  --name <run-name> \
  --max-steps 40
```

- `--mode recon`：只读侦察。
- `--mode scan`：侦察 + 发现，不做进一步验证动作。
- `--mode full`：完整流程，直到任务要求的结果。
- 目标若是 `*.env.ctf2.wetolink.com`，工作区约定先用 `python3 工具/target_alias.py <URL> <port>` 映射为 `http://127.0.0.1:<port>/`，再把本地地址传给桥接器。
- 需要更细的动作控制时用 `--allow-actions` / `--block-actions`。
- 输出默认是 JSON；需要人读时加 `--markdown`。
- 桥接器通常运行 1–5 分钟：后台启动并等完成后读 `vulnclaw-output/<name>/run_summary.json`；过程状态在 `vulnclaw-output/<name>.bridge_status.json`。在 Antigravity 中，`run_command` 建议设置 `WaitMsBeforeAsync=1000`、`NotificationTimeoutSeconds=300`。

## 任务书模板

```
预检：<ok / pending（缺 X，降级为 Y） / broken（缺 Y，需用户提供）>
目标：<URL/IP/主机>
范围：host/port/path
已知事实：<页面/源码/响应头/之前的运行摘要>
已经测过什么：<已探测的端点/参数/动作，避免重复>
要确认的问题：<具体的假设或参数行为>
期望产出：<事实、证据路径、确认的发现（标 evidence 档：observed/derived）>
停止条件：<拿到结果 / 达到轮次 / 发现阻塞>
```

子 agent 派活再补一行：`你是叶子，不要再委派。`

## 读结果

桥接 JSON 的关键字段：

- `ok` / `vulnclaw_exit` / `timed_out`
- `findings`（verified / candidates / total）
- `facts`（VulnClaw 提取的事实）
- `constraint_violations`（被范围或动作限制阻断的操作）
- `report_path`、`summary_md`、`session_json`、`artifacts_dir`

拿到 JSON 后：

1. 先看 `ok` 和 `constraint_violations`；被阻断时调整范围/模式，不要原样重试。
2. 再看 `facts` 与 `findings`，与已知事实核对；把需要复核的点写进下一份任务书。
3. 默认读 `summary_md` 与 `run_summary.json`；`report_path` 仅按需取与任务直接相关的短段落，不要整篇读入。需要原始细节时只读 `session_json` 中与任务相关的短片段。
4. 结束时把可复现命令、证据路径、确认的结论写入报告。

## 续跑与并行

- 续跑同一运行：`--resume-run <name>`。
- 并发闸门：同一目标默认 1 个 run，最多 3 个；每次用不同 `--name`，避免状态互相覆盖；派下一个前先读上一个的 `run_summary.json` / `.bridge_status.json`。
- 父核账：`run_summary` 的发现视为 `claimed`，对照证据指针与 `constraint_violations` 核成 `observed` 后再进报告。
- 超时或被中断：保留 `run_summary.json`，读 `log_tail` 和 `bridge_log`，再决定是否续跑。

## 工具清单

工作区工具清单由桥接器自动注入给 VulnClaw；主智能体无需直接读取工具清单文件。

## 协作闭环（Claude 规划 + VulnClaw 自主迭代）

当任务需要「Claude 持续提出攻击思路、VulnClaw 独立执行并回传结果、再自动迭代」时，
使用协作编排器而不是单次桥接调用：

```bash
./工具/vulnclaw-coop/coop-run TARGET \
  --goal "<成功条件>" \
  --task "<原始任务>" \
  --name <coop-run-name> \
  --max-rounds 3 --max-steps 30 --timeout 600
```

- Claude 以无工具、严格 JSON Schema 模式担任 planner/judge；VulnClaw 通过
  `coop_*` MCP 工具领取 idea 队列、调度工具、记录 finding，并在本轮内自主追加子 idea。
- 状态与证据在 `vulnclaw-output/<name>/`；最终读 `final_report.md` / `final_report.json`。
- 首次使用或 VulnClaw 升级后运行
  `~/.local/venvs/vulnclaw/bin/python 工具/vulnclaw-coop/install_coop.py`（可 `--rollback`）。
- 详细架构、参数与状态文件见 `工具/vulnclaw-coop/README.md`。
