---
trigger: always_on
description: 执行型工作交给 VulnClaw 桥接器；Antigravity 负责目标拆解、任务书、结果裁决和报告。
---

# 执行分工

- 需要动手的 HTTP/网络探测、端点枚举、参数验证、扫描或复现时，默认调用 VulnClaw 桥接器：
  `./工具/vulnclaw-bridge/vulnclaw-run <TARGET> --mode <recon|scan|full> --scope <web|full> --task "<任务书>" --name <run-name>`
- 按 `.agents/skills/` 的 redteam 技能执行进攻/利用链时，可以在当前会话直接加载技能并按技能命令执行（`./kali.sh` / 本机工具），也可以把技能名与任务书写进 `vulnclaw-run --task` 交给 VulnClaw；两条路径都按技能纪律与证据落盘。
- Antigravity 的职责：
  1. 读题/读上下文，判断目标、范围、假设和停止条件；
  2. 写任务书给 VulnClaw（目标、已知事实、要确认的问题、期望产出）；
  3. 读取桥接器返回的 JSON 摘要和 `run_summary.md`，核对证据；
  4. 决定下一步：补充任务、换模式、或写最终报告。
- 任务书用中性工程语言；不要把大量原始输出或长 payload 塞进对话。VulnClaw 自带工作区工具清单（[TOOLS.md](../../工具/vulnclaw-bridge/TOOLS.md)）。
- 桥接器把日志/状态放在 `vulnclaw-output/<run-name>/`，VulnClaw 报告通常在 `~/.vulnclaw/runs/<slug>/`；摘要 JSON 含 `findings`、`facts`、`constraint_violations`、`report_path`。
- 结果读取：默认读 `run_summary.json` / `run_summary.md`；`report_path` 仅按需取与任务直接相关的短段落，不要整篇读入。需要原始细节时只读 `session_json` 中相关片段。
- 同一目标并行执行时用不同 `--name`；续跑用 `--resume-run <name>`。被拦截时先读 `constraint_violations`，再调整范围/动作。
- 桥接器通常运行 1–5 分钟：`run_command` 用 `WaitMsBeforeAsync=1000`、`NotificationTimeoutSeconds=300` 后台启动；收到完成通知后读 `vulnclaw-output/<name>/run_summary.json`（过程状态在 `vulnclaw-output/<name>.bridge_status.json`）。
- 命令、证据和最终报告的验收由 Antigravity 负责；VulnClaw 只负责执行与取证。
- 需要完整利用链（凭据测试、上传/写文件、隧道、横向）时，任务书写明要加载的 redteam 技能（`.agents/skills/`），由执行方按技能执行。
- 需要 Claude 与 VulnClaw 自动迭代（提出思路 → 执行 → 判断 → 再执行）时，使用
  `./工具/vulnclaw-coop/coop-run`；结果读 `vulnclaw-output/<name>/final_report.md`。

## 任务书四件套

- **目标/范围**：目标、host/port/path、停止条件。
- **已知信息**：页面、源码、响应头、之前运行摘要里的可用事实。
- **已经测过什么**：已探测过的端点、参数、动作，避免重复打。
- **期望产出**：事实、证据路径、确认的发现（标证据档）；子 agent 派活另注明"你是叶子，不要再委派"。

## 并发闸门

- 同一目标默认 1 个 run，最多 3 个；并行必须用不同 `--name` 占位。
- 派下一个前，先读上一个的 `run_summary.json` 与 `vulnclaw-output/<name>.bridge_status.json`，不读回执不派下一个。
- 角色不交叉：执行器只执行；规划、裁决留在主 agent。

## 父 agent 核账

- `run_summary` 里的发现视为 `claimed`，不直接采信；对照证据指针与 `constraint_violations`，能追到 `observed` 的才写进报告（见 `工具/retest-checklist.md`）。
