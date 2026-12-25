<div align="center">

# CTF Duo

**双智能体协作的 CTF / 授权靶场解题框架**

*Claude 负责思考与判断 · VulnClaw 负责执行与取证*

[![License: GPL v3](https://img.shields.io/badge/License-GPLv3-blue.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB.svg?logo=python&logoColor=white)](https://www.python.org/)
[![tests](https://github.com/youqie384/ctf-duo/actions/workflows/tests.yml/badge.svg)](https://github.com/youqie384/ctf-duo/actions/workflows/tests.yml)
[![PRs Welcome](https://img.shields.io/badge/PRs-welcome-brightgreen.svg)](https://github.com/youqie384/ctf-duo/pulls)

[快速开始](#-快速开始) ·
[完整搭建 SETUP.md](SETUP.md) ·
[工作原理](#-工作原理) ·
[仓库结构](#-仓库结构) ·
[核心机制](#-核心机制) ·
[许可证](#-许可证)

</div>

---

## 简介

**CTF Duo** 把「思考 / 判断」与「动手执行 / 取证」拆给两个真正互相配合的智能体，通过共享文件控制面与 `coop_*` MCP 工具闭环协作，直到产出**可复现的证据**与**最终报告**。它面向 CTF 比赛与授权靶场的 Web、红队题目，强调证据落地、上下文治理与授权边界。

- **Claude** —— 以 `claude -p --bare --tools "" --json-schema ...` 无工具模式运行，只做规划与判断，输出严格 JSON。
- **VulnClaw** —— 独立执行器，在 solve 循环里调度 MCP 工具（HexStrike / pwn-mcp / rea / cyberchef-mcp / sage-repl）、Kali VM 与主机工具；通过 `coop_*` MCP 领取 idea、回写证据与 finding，并可自主追加子 idea。
- **控制面** —— `vulnclaw-output/<run>/` 下的 JSON / JSONL 文件与 evidence 目录，双方可审计，人工也可直接读。

> ⚠️ **授权声明**：本项目仅用于**已获授权的目标**与 CTF / 练习环境。使用者须自行确认授权，并遵守当地法律法规与平台规则。请勿用于未授权目标。

> 📦 **开箱即用程度（请先读）**：本仓库提供的是**协作编排层 + 方法论 + 执行工具适配**，它依赖若干外部组件才能完整运行。
> 其中 **VulnClaw 执行器必需**（PyPI 公开）；**HexStrike 需自建 Kali VM**；pwn-mcp / rea 代理已随仓库提供，但各自依赖公开工具与可选引擎。
> 哪些必装、哪些可选、不装会怎样、以及每一步怎么搭——见 **[SETUP.md](SETUP.md)** 的「依赖分级」与分步指南。
> 只想先验证闭环：VulnClaw + 本仓库 + heuristic 兜底脑 + 本地 fixture 即可（无需 Claude / Kali）。

## ✨ 特性

- 🔁 **规划—执行—判断闭环**：Claude 提出 idea → VulnClaw 执行取证 → Claude 裁决 → 迭代，直至目标达成。
- 🧾 **证据驱动**：每个结论附命令、退出码与证据指针；内置 Retest 三态闸门，杜绝假阳性进报告。
- 🧠 **上下文治理**：输出压缩 + 状态摘要，原始记录落盘可回溯，避免上下文膨胀。
- 🛡️ **授权边界内置**：目标范围、停手条件、脱敏纪律写进规则与技能。
- 🧰 **25 个技能 + 5 条规则**：覆盖侦察、漏洞扫描、利用、内网横向与报告。
- 🧪 **自带验收**：单元测试、MCP 冒烟、本地 fixture 端到端回归。

## 🏗️ 架构

```
┌──────────────────────────────┐
│ Claude（headless planner/judge）│  理解任务 → 提出 idea → 判断结果
└──────────────┬───────────────┘
               │ mission / ideas / feedback / findings
               ▼
┌──────────────────────────────┐
│ 共享控制面（文件 + coop_* MCP）  │  observations / findings / evidence
└──────────────┬───────────────┘
               │ coop_* MCP tools（stdio）
               ▼
┌──────────────────────────────┐
│ VulnClaw（独立执行器）          │  领 idea → 调度工具 → 取证 → 回写 → 下一个
└──────────────┬───────────────┘
               │ vulnclaw-bridge/run_summary.json
               ▼
        Claude 判断下一轮 / 结束 → final_report.md / json
```

## 📦 仓库结构

```
.
├── CLAUDE.md / AGENTS.md      链路用法、执行标准、边界、已知坑（常驻指令）
├── install.sh                 Linux 一键安装脚本（幂等 / --dry-run / 可裁剪）
├── SETUP.md                   从零搭建完整环境的分步指南（依赖分级 + 降级路径）
├── CHANGELOG.md               版本变更记录
├── kali.sh                    Kali VM 统一入口（libvirt 自动开机 / 找 IP / SSH）
├── kali/                      Kali VM 定义（Vagrantfile + VM 内 provision.sh，装 HexStrike）
├── config/
│   └── vulnclaw.config.example.yaml   VulnClaw MCP 配置模板（占位符 + 网络命名空间说明）
├── mcp/                       执行工具适配层（随仓库提供）
│   ├── hexstrike-mcp/         HexStrike 压缩代理（4 元工具路由 Kali VM 内 150 工具）
│   ├── rea-mcp/               REA 白名单代理 + tools.json
│   └── pwn-mcp/               ctf-debugger 源码（Pwn 调试，路径无关启动器）
├── 工具/
│   ├── vulnclaw-coop/         协作编排器 coop-run + 状态层 + MCP + prompts + 安装器 + fixtures + tests
│   ├── vulnclaw-bridge/       单次桥接 vulnclaw-run + 摘要采集 + TOOLS.md
│   ├── target_alias.py        练习实例 → 127.0.0.1:<port> 映射（自包含 stdlib）
│   ├── output-preview.py      输出压缩（短预览 + 原始落盘）
│   ├── state-summary.py       状态摘要（每 30 次工具调用注入三栏摘要）
│   └── retest-checklist.md    Retest 闸门检查单
├── .agents/skills/            25 个技能（vulnclaw-bridge + redteam 套件 + ctf2-web）
├── .agents/rules/             5 条规则（engagement / preflight / lab-authorization / delegation / redteam）
├── .claude/settings.json      Claude Code 权限白名单；skills/ 为 .agents/skills 的符号链接
├── .github/workflows/tests.yml  CI（Python 3.10 / 3.12 跑 coop 单测）
├── requirements-dev.txt       主机侧测试依赖
├── vulnclaw-output/           运行产物与控制面（运行时生成，不入库）
└── 01-报告/ 02-截图/ 03-资产测绘/ 04-证据/ 05-复现脚本/
```

## 🔧 环境依赖

> 完整的依赖分级（必需 / 推荐 / 可选）、获取方式与逐步搭建见 **[SETUP.md](SETUP.md)**。下表仅为概览。

| 依赖 | 说明 |
|---|---|
| **Claude Code CLI** | `claude -p` 可用；planner / judge 经 `--bare --tools "" --json-schema` 调用 |
| **VulnClaw** | `vulnclaw` 命令可用；示例 venv 位于 `~/.local/venvs/vulnclaw` |
| **VulnClaw MCP 配置** | `~/.vulnclaw/config.yaml`：hexstrike、pwn-mcp、rea、cyberchef-mcp、sage-repl 等 stdio 服务 |
| **Python 3.10+** | 主机侧工具以 stdlib 为主；VulnClaw 侧需 `mcp` 库 |
| **Kali VM**（可选） | libvirt domain `kali` + SSH；`./kali.sh` 自动开机 / 解析 IP / 同步 `~/.ssh/config` |
| **红队工具**（可选） | 部分技能引用 `$DSH_HOME` / `~/.dsh/redteam/toolkit/` 下的二进制，按本机路径调整 |

## 🚀 快速开始

### 方式一：一键安装（推荐）

```bash
git clone https://github.com/youqie384/ctf-duo.git
cd ctf-duo
./install.sh                 # 完整安装：系统工具/Node/uv/Claude Code/VulnClaw/pwn-mcp/rea/sage/nuclei + Kali VM
```

`install.sh` 幂等、可 `--dry-run` 预览，支持按需裁剪：

| 参数 | 作用 |
|---|---|
| `--no-kali` | 跳过 Kali VM（仅主机侧） |
| `--minimal` | 最小闭环：VulnClaw + coop + node + uv + Claude Code |
| `--no-sage` | 跳过 SageMath（体积大） |
| `--no-re` | 跳过 rea / cyberchef |
| `--dry-run` | 只打印将执行的动作，不实际安装 |

> 仍需手动：运行 `claude` 登录（需 Anthropic 账号）；Kali VM 需机器支持 KVM 硬件虚拟化。脚本结尾会提示。

### 方式二：手动搭建

> 前置：已按 [SETUP.md](SETUP.md) 装好 VulnClaw（必需）并按需配置 MCP。下面演示最小闭环（本地 fixture）。

```bash
git clone https://github.com/youqie384/ctf-duo.git
cd ctf-duo

# 1. 安装 / 校验 VulnClaw 侧 coop 适配（首次或升级后；会把全局 coop MCP 指向本工作区）
~/.local/venvs/vulnclaw/bin/python 工具/vulnclaw-coop/install_coop.py

# 2. 启动本地练习服务（验收用，仅监听 127.0.0.1）
python3 工具/vulnclaw-coop/fixtures/vuln_calc_server.py --port 18091

# 3. Claude ↔ VulnClaw 完整闭环
./工具/vulnclaw-coop/coop-run http://127.0.0.1:18091/ \
  --goal "读取 /tmp/vulnclaw-coop-flag-18091.txt 并给出其中的 flag" \
  --task "本地 Calc Lab 练习服务；确认漏洞并读取 flag" \
  --name coop-1 --max-rounds 2 --max-steps 25 --timeout 600
```

**单次桥接**（只跑一次 VulnClaw，不迭代）：

```bash
./工具/vulnclaw-bridge/vulnclaw-run <TARGET> --mode full --scope web --task "<任务书>" --name <run>
```

| 模式 | 结果文件 |
|---|---|
| coop 闭环 | `vulnclaw-output/<run>/final_report.md` / `final_report.json` |
| 单次桥接 | `vulnclaw-output/<run>/run_summary.json` / `run_summary.md` |

架构、参数与状态文件详见 [`工具/vulnclaw-coop/README.md`](工具/vulnclaw-coop/README.md) 与 [`工具/vulnclaw-bridge/README.md`](工具/vulnclaw-bridge/README.md)。

## ⚙️ 工作原理

一轮 `coop-run` 里发生的事：

1. 编排器写 `mission.json`，调用 Claude planner（严格 JSON Schema）生成任务理解、成功标准与 3–6 个 idea。
2. idea 写入 `ideas.json`；写 `coop_contract.md`；把指针文件 `vulnclaw-output/.coop_active.json` 指向本轮 run。
3. 调用 `vulnclaw-run`（默认 `--engine solve`），任务书要求 VulnClaw 使用 `coop-executor` skill 与 `coop_*` 工具。
4. VulnClaw 在 solve 循环中：`coop_mission` 读任务 → 反复 `coop_next_idea` 领 idea → 选工具执行 → `coop_update_idea`；确认漏洞时 `coop_record_finding`；发现新路径时 `coop_add_idea`（可带 `parent_id`），实现执行中自主迭代。
5. 每轮结束，编排器把 VulnClaw 摘要与 findings / observations 交给 Claude judge，产出裁决、新 idea 与下一轮 brief；直到 goal 达成或达到轮数上限。
6. 生成 `final_report.md` / `final_report.json`，含每轮摘要、verified / candidate findings、证据路径与 flag。

**指针单例**：`.coop_active.json` 带 pid 心跳；启动守卫拒绝并发劫持（`--force` 接管）；退出自动清理；run 终态后执行器写入被拒绝。

## 🧩 核心机制

### Retest 闸门（报告质量门）

候选漏洞写提交稿前强制三态判定：

| 判定 | 条件 | 去向 |
|---|---|---|
| **确认** | 最小复现成功 + 两次独立复现一致 + 影响明确 | 进 `01-报告/` |
| **不可利用** | 前置条件不成立 / 无法复现 | 留内部分析稿，标原因 |
| **假阳性** | 扫描器误报 / 响应差异不构成漏洞 | 丢弃，记判定依据 |

每个候选项附最小复现脚本（`05-复现脚本/`）、复现次数与结果、影响说明、证据指针（`04-证据/`、`02-截图/`）。检查单见 [`工具/retest-checklist.md`](工具/retest-checklist.md)。coop 链路内置同口径闸门 `goal_evidence_grounded`：无 verified finding 或 flag 不在证据里时拒绝 `goal_achieved`。

### 上下文治理

- **输出压缩**：HTML / JS / CSS / JSON 只回短预览，原始输出必落盘 `03-资产测绘/` 或 `04-证据/`，预览带文件指针。
- **状态摘要**：`state-summary.py --tick`；摘要只索引，原始记录仍归档。
- **角色隔离**：报告生成角色只读；flag / 漏洞判别器只做判别，判不出 handoff 回主 agent。

### 边界与授权

- 目标范围见 [`.agents/rules/20-lab-authorization.md`](.agents/rules/20-lab-authorization.md)：自有环境、Kali VM、docker、`127.0.0.1` / `localhost` / `*.local`、用户给出的练习实例 / 指定目标；其他公网主机先用 `[TARGET]` 占位。
- 授权范围内允许完整进攻链；凭据 / Cookie / 回显只落 `04-证据/` 或 `vulnclaw-output/`；不导出真实个人数据；不触发短信 / 邮件发送。
- 目标出现 WAF 封禁后停止对该主机请求，记录时间并换目标。

## 🧪 测试

| 项 | 命令 | 结果 |
|---|---|---|
| 单元测试 | `python3 -m pytest -q 工具/vulnclaw-coop/tests/test_coop_state.py 工具/vulnclaw-coop/tests/test_coop_run.py` | 19 passed |
| MCP 冒烟 | `~/.local/venvs/vulnclaw/bin/python 工具/vulnclaw-coop/tests/test_mcp_smoke.py` | MCP SMOKE OK |
| 安装校验 | `install_coop.py` | verify 全 true |
| Kali 入口 | `./kali.sh --status` | 开机、IP、SSH 可达 |
| 端到端回归 | `coop-run`（heuristic 脑 + 真实 VulnClaw，fixture 18091） | 1 轮 goal_achieved=True，verified=2 / candidate=1 |

## 📝 说明

- 本仓库只包含「工作模式」本身：规则、技能、编排器、桥接器、工具与文档；**不含任何比赛 / 靶场运行产物**（`vulnclaw-output/`、`01-报告/` 等已 `.gitignore`）。
- 部分文档 / 技能沿用原始工作环境的命名（如 `Antigravity`、`dsh`、`ctf2.wetolink.com` 示例地址），按需替换为你自己的工具与目标。
- 技能与工具中的进攻性命令仅面向授权靶场；请勿用于未授权目标。

## 📄 许可证

本项目采用 **[GNU General Public License v3.0](LICENSE)**（GPL-3.0）。

这是一份**强 Copyleft** 许可证：任何基于本项目的衍生作品、修改与再分发，都必须以相同的 GPL-3.0 许可证开源，并保留版权声明与许可证文本。简言之——**后续增改必定开源**。

```
Copyright (C) 2026 youqie384

This program is free software: you can redistribute it and/or modify
it under the terms of the GNU General Public License as published by
the Free Software Foundation, either version 3 of the License, or
(at your option) any later version.
```

## 🙏 致谢

- [Claude Code](https://claude.ai/code) —— 规划与判断智能体运行时
- VulnClaw —— 独立执行器
- HexStrike / pwn-mcp / rea / cyberchef-mcp / sage-repl —— MCP 工具链
