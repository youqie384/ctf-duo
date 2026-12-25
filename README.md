# Claude × VulnClaw — CTF 比赛协作链路

一套可复用的 CTF / 授权靶场「工作模式」：把 **思考与判断** 交给 Claude，把 **动手执行与取证** 交给 VulnClaw，两者通过共享文件控制面与 `coop_*` MCP 工具闭环协作，直到产出可复现的证据与最终报告。

```
Claude（headless planner/judge，严格 JSON）
   │ mission / ideas / feedback / findings（文件控制面 + coop_* MCP）
VulnClaw（独立执行器，自动调度工具、取证、自主追加子 idea）
   │ vulnclaw-bridge/run_summary.json
Claude 判断下一轮 / 结束 → final_report.md/json
```

- **Claude**：以 `claude -p --bare --tools "" --json-schema ...` 无工具模式运行，只做规划与判断，输出严格 JSON。
- **VulnClaw**：经 `工具/vulnclaw-bridge/vulnclaw-run` 启动 `vulnclaw run --engine solve`，在 solve 循环里调度 MCP 工具（HexStrike / pwn-mcp / rea / cyberchef-mcp / sage-repl）、Kali VM 与主机工具；通过 `coop_*` MCP 领取 idea、回写证据与 finding，并可自主追加子 idea。
- **控制面**：`vulnclaw-output/<run>/` 下的 JSON / JSONL 文件与 evidence 目录，双方可审计，人工也可直接读。

## 仓库布局

```
.
├── CLAUDE.md / AGENTS.md      链路用法、执行标准、边界、已知坑（给 Claude / 其他 agent 的常驻指令）
├── kali.sh                    Kali VM 统一入口（libvirt 自动开机/找 IP/SSH）
├── 工具/
│   ├── vulnclaw-coop/         协作编排器 coop-run + coop_state + coop_mcp + prompts + install_coop + tool_catalog + skill + fixtures + tests
│   ├── vulnclaw-bridge/       单次桥接 vulnclaw-run + vulnclaw_summary + TOOLS.md
│   ├── target_alias.py        练习实例 → 127.0.0.1:<port> 映射（自包含 stdlib）
│   ├── output-preview.py      输出压缩（短预览 + 原始落盘）
│   ├── state-summary.py       状态摘要（每 30 次工具调用注入三栏摘要）
│   └── retest-checklist.md    Retest 闸门检查单
├── .agents/skills/            25 个技能（vulnclaw-bridge + redteam 套件 + ctf2-web）
├── .agents/rules/             10-engagement / 15-preflight / 20-lab-authorization / 40-vulnclaw-delegation / 45-redteam
├── .claude/settings.json      Claude Code 权限白名单；skills/ 为 .agents/skills 的符号链接
├── vulnclaw-output/           运行产物与控制面（运行时生成，不入库）
└── 01-报告/ 02-截图/ 03-资产测绘/ 04-证据/ 05-复现脚本/
```

## 环境依赖

- **Claude Code CLI**：`claude -p` 可用（planner/judge 通过 `--bare --tools "" --json-schema` 调用）。
- **VulnClaw**：`vulnclaw` 命令可用；示例 venv 位于 `~/.local/venvs/vulnclaw`，`install_coop.py` 默认用其中的 python 运行（可换成你自己的 venv python）。
- **VulnClaw MCP 配置**（`~/.vulnclaw/config.yaml`）：hexstrike、pwn-mcp、rea、cyberchef-mcp、sage-repl 等 stdio MCP 服务。
- **Python 3.10+**（主机侧工具以 stdlib 为主；VulnClaw 侧需要 `mcp` 库）。
- **（可选）Kali VM**：libvirt domain `kali` + SSH 配置（`./kali.sh` 会自动开机、解析 IP、同步 `~/.ssh/config`）；`kali.sh` 顶部的 MAC / 域名 / 用户等为示例值，按自己的 VM 修改。
- **（可选）红队技能包工具**：部分 skill 引用 `$DSH_HOME` / `~/.dsh/redteam/toolkit/` 下的二进制（fscan / gogo / frp / chisel / suo5 等），按本机实际路径调整即可。

## 快速开始

```bash
cd claude-vulnclaw-workflow

# 1. 安装/校验 VulnClaw 侧 coop 适配（首次或升级后；会把全局 coop MCP 指向本工作区）
~/.local/venvs/vulnclaw/bin/python 工具/vulnclaw-coop/install_coop.py

# 2. 本地练习服务（验收用，仅监听 127.0.0.1）
python3 工具/vulnclaw-coop/fixtures/vuln_calc_server.py --port 18091

# 3. Claude ↔ VulnClaw 完整闭环
./工具/vulnclaw-coop/coop-run http://127.0.0.1:18091/ \
  --goal "读取 /tmp/vulnclaw-coop-flag-18091.txt 并给出其中的 flag" \
  --task "本地 Calc Lab 练习服务；确认漏洞并读取 flag" \
  --name coop-1 --max-rounds 2 --max-steps 25 --timeout 600

# 单次桥接（只跑一次 VulnClaw，不迭代）
./工具/vulnclaw-bridge/vulnclaw-run <TARGET> --mode full --scope web --task "<任务书>" --name <run>
```

- coop 结果读 `vulnclaw-output/<run>/final_report.md` / `final_report.json`。
- 单次桥接结果读 `vulnclaw-output/<run>/run_summary.json` / `run_summary.md`。
- 架构、参数、状态文件详见 `工具/vulnclaw-coop/README.md` 与 `工具/vulnclaw-bridge/README.md`。

## 协作闭环（coop-run）一轮里发生了什么

1. 编排器写 `mission.json`，调用 Claude planner（严格 JSON Schema）生成任务理解、成功标准与 3–6 个 idea。
2. idea 写入 `ideas.json`；写 `coop_contract.md`；把指针文件 `vulnclaw-output/.coop_active.json` 指向本轮 run。
3. 调用 `vulnclaw-run`（默认 `--engine solve`），任务书要求 VulnClaw 使用 `coop-executor` skill 与 `coop_*` 工具。
4. VulnClaw 在 solve 循环中：`coop_mission` 读任务；反复 `coop_next_idea` 领 idea → 选工具执行 → `coop_update_idea`；确认漏洞时 `coop_record_finding`；发现新路径时 `coop_add_idea`（可带 `parent_id`），实现执行中自主迭代。
5. 每轮结束，编排器把 VulnClaw 摘要与 findings / observations 交给 Claude judge，产出裁决、新 idea 与下一轮 brief；直到 goal 达成或达到轮数上限。
6. 生成 `final_report.md` / `final_report.json`，含每轮摘要、verified / candidate findings、证据路径与 flag。

指针单例：`.coop_active.json` 带 pid 心跳；启动守卫拒绝并发劫持（`--force` 接管）；退出自动清理；run 终态后执行器写入被拒绝。

## 关键机制

### Retest 闸门（报告质量门）

候选漏洞写提交稿前强制三态判定：

- **确认**：最小复现成功 + 两次独立复现一致 + 影响明确 → 进 `01-报告/`
- **不可利用**：前置条件不成立 / 无法复现 → 留内部分析稿，标原因
- **假阳性**：扫描器误报 / 响应差异不构成漏洞 → 丢弃，记判定依据

每个候选项附最小复现脚本（`05-复现脚本/`）、复现次数与结果、影响说明、证据指针（`04-证据/`、`02-截图/`）。检查单见 `工具/retest-checklist.md`。coop 链路内置同口径闸门 `goal_evidence_grounded`：无 verified finding 或 flag 不在证据里时拒绝 `goal_achieved`。

### 上下文治理

- 输出压缩：HTML/JS/CSS/JSON 只回短预览，原始输出必落盘 `03-资产测绘/` 或 `04-证据/`，预览带文件指针。
- 状态摘要：`state-summary.py --tick`；摘要只索引，原始记录仍归档。
- 报告生成角色只读；flag / 漏洞判别器只做判别，判不出 handoff 回主 agent。

### 边界与授权

- 目标范围见 `.agents/rules/20-lab-authorization.md`：自有环境、Kali VM、docker、127.0.0.1 / localhost / *.local、用户给出的练习实例 / 指定目标；其他公网主机先用 `[TARGET]` 占位。
- 授权范围内允许完整进攻链；凭据 / Cookie / 回显只落 `04-证据/` 或 `vulnclaw-output/`；不导出真实个人数据；不触发短信 / 邮件发送。
- 目标出现 WAF 封禁后停止对该主机请求，记录时间并换目标。
- 本仓库仅用于**授权目标**与 CTF / 练习环境；使用者需自行确认授权并遵守当地法律与平台规则。

## 验证

| 项 | 命令 | 结果 |
|---|---|---|
| 单测 | `python3 -m pytest -q 工具/vulnclaw-coop/tests/test_coop_state.py 工具/vulnclaw-coop/tests/test_coop_run.py` | 19 passed |
| MCP 冒烟 | `~/.local/venvs/vulnclaw/bin/python 工具/vulnclaw-coop/tests/test_mcp_smoke.py` | MCP SMOKE OK |
| 安装校验 | `install_coop.py` | verify 全 true |
| Kali 入口 | `./kali.sh --status` | 开机、IP、SSH 可达 |
| 真实端到端回归 | `coop-run`（heuristic 脑 + 真实 VulnClaw，fixture 18091） | 1 轮 goal_achieved=True，verified=2 / candidate=1，exit=0 |

## 说明

- 本仓库只包含「工作模式」本身：规则、技能、编排器、桥接器、工具与文档；不含任何比赛 / 靶场运行产物（`vulnclaw-output/`、`01-报告/` 等已 `.gitignore`）。
- 部分文档 / 技能沿用原始工作环境的命名（如 `Antigravity`、`dsh`、`ctf2.wetolink.com` 示例地址），按需替换为你自己的工具与目标。
- 技能与工具中的进攻性命令仅面向授权靶场；请勿用于未授权目标。
