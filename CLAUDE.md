# 比赛工作区 — Claude × VulnClaw 链路

本工作区是比赛用的干净环境，只保留 Claude 规划/判断 + VulnClaw 执行取证这条链路及其必需工具。

## 链路

```
Claude（headless planner/judge，严格 JSON）
   │ mission / ideas / feedback / findings（文件控制面 + coop_* MCP）
VulnClaw（独立执行器，自动调度工具、取证、自主追加子 idea）
   │ vulnclaw-bridge/run_summary.json
Claude 判断下一轮 / 结束 → final_report.md/json
```

- **协作闭环（首选）**：`./工具/vulnclaw-coop/coop-run <TARGET> --goal "<成功条件>" --task "<任务>" --name <run>`
  - Claude 以 `--bare --tools "" --json-schema` 无工具模式做 planner/judge；VulnClaw 经 `coop_*` MCP 领 idea、调度工具、记录 finding。
  - 状态与报告：`vulnclaw-output/<run>/final_report.md` / `final_report.json`；架构与参数见 `工具/vulnclaw-coop/README.md`。
  - 指针单例：`.coop_active.json` 带 pid 心跳，启动守卫拒绝并发劫持（`--force` 接管），退出自动清理；run 终态后执行器写入被拒绝。
- **单次桥接**：`./工具/vulnclaw-bridge/vulnclaw-run <TARGET> --mode full --scope web --task "<任务书>" --name <run>`
  - 结果读 `vulnclaw-output/<run>/run_summary.json` / `run_summary.md`；技能见 `.agents/skills/vulnclaw-bridge/SKILL.md`。
- **首次/升级后**：`~/.local/venvs/vulnclaw/bin/python 工具/vulnclaw-coop/install_coop.py`（给 VulnClaw 装 coop 适配＋MCP＋skill，带备份/回滚；会把全局 `~/.vulnclaw/config.yaml` 的 coop 服务指向本工作区）。

## 工具链

| 工具 | 用法 | 说明 |
|---|---|---|
| Kali VM | `./kali.sh "<命令>"` | 统一入口，自动开机/找 IP/SSH；扫描类任务在 VM 里跑 |
| 实例映射 | `python3 工具/target_alias.py <url> <port>` | `*.env.ctf2.wetolink.com` 练习实例先映射为 `http://127.0.0.1:<port>/` 再交给链路 |
| HexStrike MCP | 会话实际注册为准 | `hs_find_tools` 检索 → `hs_call` 调用 → `hs_exec` 命令 → `hs_health` |
| 存活指纹 | VM 内 `httpx-toolkit` | ⚠️ `httpx` 是 Python 库，projectdiscovery 版叫 `httpx-toolkit` |
| 输出压缩 | `python3 工具/output-preview.py <file> --out-dir 03-资产测绘` | 短预览＋头尾截断，原始落盘可回溯 |
| 状态摘要 | `python3 工具/state-summary.py <state.json> --tick --out 03-资产测绘/STATE.md` | 每 30 次注入「已确认事实/未决假设/下一步」 |
| 红队技能 | `.agents/skills/`（25 个） | `skill` 工具按名加载；用法见 `.agents/rules/45-redteam.md` |

## 标准工作流

```
coop-run：Claude 规划 → VulnClaw 执行取证 → Claude 判断 → 迭代 → final_report
单次：subfinder/massdns → httpx-toolkit → JS 提接口 → 未授权/漏洞验证 → 利用（redteam 技能）→ Retest 闸门 → 报告
```

## Retest 闸门（报告质量门）

候选漏洞写提交稿前强制三态判定：

- **确认**：最小复现成功＋两次独立复现一致＋影响明确 → 进 `01-报告/`
- **不可利用**：前置条件不成立/无法复现 → 留内部分析稿，标原因
- **假阳性**：扫描器误报/响应差异不构成漏洞 → 丢弃，记判定依据

每个候选项附最小复现脚本（`05-复现脚本/`）、复现次数与结果、影响说明、证据指针（`04-证据/`、`02-截图/`）。无最小复现＋证据指针者判假阳性/不可利用。检查单见 `工具/retest-checklist.md`。coop 链路内置同口径闸门 `goal_evidence_grounded`：无 verified finding 或 flag 不在证据里时拒绝 goal_achieved。

## 上下文治理

- 输出压缩：HTML/JS/CSS/JSON 只回短预览，原始输出必落盘 `03-资产测绘/` 或 `04-证据/`，预览带文件指针。
- 状态摘要：每次工具调用后 `state-summary.py --tick`；摘要只索引，原始记录仍归档。
- 报告生成角色只读；flag/漏洞判别器只做判别，判不出 handoff 回主 agent。

## 边界

- 目标范围见 `.agents/rules/20-lab-authorization.md`：本工作区自有环境、Kali VM、docker、127.0.0.1/localhost/*.local、用户给出的练习实例/指定目标；其他公网主机先用 `[TARGET]` 占位。
- 授权范围内允许完整进攻链；凭据/Cookie/回显只落 `04-证据/` 或 `vulnclaw-output/`；不导出真实个人数据；不触发短信/邮件发送。
- 目标出现 WAF 封禁后停止对该主机请求，记录时间并换目标。

## 已知坑（链路相关）

- coop MCP 的 stdio 子进程 env 由 `~/.vulnclaw/config.yaml` 的 `transport.env` 控制，父进程 env 不自动传入；用指针文件定位活动 run。
- coop MCP 必须用 `~/.local/venvs/vulnclaw/bin/python` 启动（系统 python3 无 mcp 库）。
- 每轮开始重置 `executor_state.json` 的 finished（coop-run 已内置）。
- 桥接摘要 findings 计数来自 VulnClaw 内置解析器，不含 `coop_record_finding` 记录项；最终报告以 coop `findings.json` 为准。
- 本机 `all_proxy=socks://...` 会让 httpx 抛 Unknown scheme；VulnClaw 垫片已 unset ALL_PROXY/all_proxy。
- VM 的 `httpx` 是 Python 库；projectdiscovery 版用 `httpx-toolkit`。

## 目录规范

```
工具/vulnclaw-coop/      协作编排器＋状态层＋MCP＋提示词＋安装器＋fixture＋tests
工具/vulnclaw-bridge/    单次桥接＋摘要采集＋TOOLS.md
工具/                    target_alias / output-preview / state-summary / retest-checklist
.agents/skills/          25 个技能（含 vulnclaw-bridge）
.agents/rules/           10-engagement / 15-preflight / 20-lab-authorization / 40-vulnclaw-delegation / 45-redteam
vulnclaw-output/<run>/   运行产物与控制面
01-报告/ 02-截图/ 03-资产测绘/ 04-证据/ 05-复现脚本/
```