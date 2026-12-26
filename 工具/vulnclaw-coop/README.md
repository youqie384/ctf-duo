# VulnClaw × Claude 协作解题系统

把「思考」和「执行」拆成两个真正互相配合的智能体：

```
┌──────────────────────────────┐
│ Claude（headless Claude Code）│
│ 理解任务 → 提出 idea → 判断结果 │
└──────────────┬───────────────┘
               │ mission.json / ideas.json / feedback.json
               ▼
┌──────────────────────────────┐
│ 共享控制面（文件 + coop_* MCP）│
│ observations / findings       │
└──────────────┬───────────────┘
               │ coop_* MCP tools（stdio）
               ▼
┌──────────────────────────────┐
│ VulnClaw（独立执行器）          │
│ 领取 idea → 调度攻击工具 → 取证   │
│ → 回写结果 → 继续下一个 idea      │
└──────────────┬───────────────┘
               │ vulnclaw-bridge/run_summary.json
               ▼
        Claude 判断下一轮 / 结束
```

- **Claude**：用 `claude -p --bare --tools "" --json-schema ...` 以无工具模式运行，只做规划与判断，输出严格 JSON。
- **VulnClaw**：通过 `vulnclaw-bridge/vulnclaw-run` 启动 `vulnclaw run --engine solve`，在 solve 循环里自动调度工具；通过 `coop_*` MCP 工具读取 Claude 的 idea 队列并回写证据。
- **控制面**：`vulnclaw-output/<run-name>/` 下的 JSON/JSONL 文件，两个智能体都能审计，人工也能直接读。

## 组件

| 文件 | 作用 |
|---|---|
| `coop-run` | 主编排器：Claude 规划 → VulnClaw 执行 → Claude 判断 → 下一轮 → 最终报告 |
| `coop_state.py` | 共享状态层：mission / ideas / observations / findings / 文件锁 / 工具目录检索 |
| `coop_mcp.py` | VulnClaw 加载的 MCP 服务器，暴露 10 个 `coop_*` 工具 |
| `prompts.py` | Claude 规划/判断的系统提示、JSON Schema、上下文压缩 |
| `tool_catalog.json` | 攻击工具调度索引：网络侦察、Web 发现、漏洞扫描、利用、逆向、PWN、密码、取证、后利用等 |
| `skill/coop-executor/SKILL.md` | 安装到 `~/.vulnclaw/skills/` 的执行器 skill |
| `install_coop.py` | 给 VulnClaw 安装补丁 + MCP 配置 + skill（带备份/回滚） |
| `fixtures/vuln_calc_server.py` | 本地命令注入练习服务（仅 127.0.0.1），用于端到端验收 |
| `tests/` | 状态层、MCP 协议、两智能体编排的单元测试 |

## 快速开始

```bash
cd ctf-duo

# 1. 安装 VulnClaw 侧适配（首次或升级后）
~/.local/venvs/vulnclaw/bin/python 工具/vulnclaw-coop/install_coop.py

# 2. 启动本地练习服务（验收用）
python3 工具/vulnclaw-coop/fixtures/vuln_calc_server.py --port 18091

# 3. 跑完整的 Claude ↔ VulnClaw 闭环
./工具/vulnclaw-coop/coop-run http://127.0.0.1:18091/ \
  --goal "读取 /tmp/vulnclaw-coop-flag-18091.txt 并给出其中的 flag" \
  --task "本地 Calc Lab 练习服务；确认漏洞并读取 flag" \
  --name coop-calc-1 \
  --max-rounds 2 --max-steps 25 --timeout 600
```

输出：

- 终端 JSON：`status`、`goal_achieved`、`findings`、`flags`、路径。
- `vulnclaw-output/<name>/final_report.md` 与 `final_report.json`：完整发现/利用链、每轮摘要、证据路径。
- 每轮 VulnClaw 的原始摘要：`vulnclaw-output/<name>/rounds/round-NN/`。

常用参数：

| 参数 | 说明 |
|---|---|
| `--planner claude\|heuristic\|session` | 规划脑后端；默认 `claude`。`session`＝会话智能体已做好分析，直接读 `--ideas-file` 的 idea 队列，不调 headless Claude |
| `--ideas-file PATH` | 配合 `--planner session`：JSON 文件（完整 plan 对象或裸 idea 列表）。每次补队时重读，运行中向文件追加新 idea 即可在下一轮注入；坏文件直接报错，不降级模板 |
| `--judge claude\|heuristic` | 判断脑后端；默认 `claude` |
| `--max-rounds N` | 最多几轮「Claude 判断 → VulnClaw 执行」 |
| `--max-steps N` | 每轮 VulnClaw solve 的步数上限 |
| `--mode recon\|scan\|full` | 传给桥接器的动作范围，默认 `full` |
| `--scope web\|api\|full` | 传给 VulnClaw 的 scope |
| `--resume` | 继续已有 run（读取 `state.json` / `feedback.json`） |
| `--force` | 指针被另一个仍在运行的 coop run 占用时强制接管（默认拒绝启动） |
| `--report-only --name <run>` | 不执行，只根据已有状态重建 `final_report.md/json` |
| `--claude-bin` / `--claude-model` | Claude Code 可执行文件 / 模型 |
| `--fallback-heuristic` / `--no-fallback-heuristic` | Claude 调用失败时是否退回确定性规划器 |
| `--executor` | 执行器命令，默认 `工具/vulnclaw-bridge/vulnclaw-run` |

## 控制面文件

```
vulnclaw-output/<run-name>/
├── mission.json         目标、范围、成功标准、停止条件、约束
├── ideas.json           交给 VulnClaw 的 idea 队列（状态：pending/in_progress/confirmed/refuted/blocked/needs_claude）
├── observations.jsonl   VulnClaw 追加的观测（idea 领取、更新、finding）
├── findings.json        结构化 finding（verified / candidate）
├── feedback.json        Claude 最近一轮判断、裁决、新 idea、next_brief
├── executor_state.json  coop_finish 写入的结束标记（每轮开始自动重置）
├── coop_contract.md     注入 VulnClaw system prompt 的执行契约
├── planner_output.json  初始 Claude 规划
├── state.json           轮次、状态、每轮摘要、后端
├── evidence/            原始证据文件
├── rounds/round-NN/
│   ├── brief.md         VulnClaw 本轮任务书
│   ├── run_summary.json VulnClaw 桥接摘要
│   ├── judge_output.json Claude 本轮裁决
│   └── logs
├── final_report.md
└── final_report.json
```

## 一轮里发生了什么

1. 编排器写 `mission.json`，调用 Claude planner（严格 JSON Schema）生成任务理解、成功标准与 3–6 个 idea。
2. idea 写入 `ideas.json`；写 `coop_contract.md`；把指针文件 `vulnclaw-output/.coop_active.json` 指向本轮 run。
3. 调用 `vulnclaw-bridge/vulnclaw-run`（默认 `--engine solve`），任务书要求 VulnClaw 使用 `coop-executor` skill 与 `coop_*` 工具。
4. VulnClaw 在 solve 循环中：
   - `coop_mission` 读任务；
   - 反复 `coop_next_idea` 领 idea → 选工具执行 → `coop_update_idea`；
   - 确认漏洞时 `coop_record_finding`；
   - 发现新路径时 `coop_add_idea`（可带 `parent_id`），实现执行中自主迭代；
   - 队列空或目标达成时 `coop_finish`。
5. 一轮结束后，编排器把 `run_summary.json`、`observations`、`findings`、idea 板一起交给 Claude judge。
6. Claude 返回裁决、已确认事实、被证伪方向、新 idea、`goal_achieved`、`continue_round`、`next_brief`；编排器据此更新 idea 板并决定下一轮或结束。
7. 达到目标 / 最大轮次 / judge 停止时生成最终报告与 flag 候选。

## VulnClaw 侧改造（安装脚本做了什么）

全部带 `.bak-coop-*` 备份，可 `--rollback` 恢复：

1. `agent/constraint_policy.py`：把 10 个 `coop_*` 工具加入 `LOCAL_META_TOOLS`，避免被动作范围约束误判为 scan/exploit 而阻断。
2. `agent/solver.py`：在 solve 的 system prompt 末尾追加 `_coop_contract()`；当 `VULNCLAW_COOP_DIR`（或配置的指针文件）指向有效 run 时，自动注入协作契约。
3. `~/.vulnclaw/config.yaml`：新增 stdio MCP 服务 `coop`，启动 `coop_mcp.py`，并配置指针文件路径。
4. `~/.vulnclaw/skills/coop-executor/SKILL.md`：安装执行器 skill（任务书显式写 `Use VulnClaw skill coop-executor` 时正文注入）。

回滚：

```bash
~/.local/venvs/vulnclaw/bin/python 工具/vulnclaw-coop/install_coop.py --rollback
```

## 工具自动调度

`tool_catalog.json` 是统一调度索引，覆盖：

- 网络/资产：nmap、masscan、rustscan、naabu、subfinder、httpx-toolkit、whatweb、wafw00f
- Web 发现：ffuf、feroxbuster、dirsearch、arjun、katana、gau
- 漏洞扫描：nuclei、nikto
- 利用验证：sqlmap、dalfox、commix、ysoserial、python_execute/http_probe_batch
- 凭据：hydra、hashcat、john
- 逆向/移动：REA（Ghidra/JADX/apktool/ADB）、Frida
- PWN：pwn-mcp、pwntools、checksec、ROPgadget
- 密码/编码：sage-repl、cyberchef-mcp、RsaCtfTool、xortool
- 取证/流量：binwalk、foremost、exiftool、steghide、zsteg、tshark、tcpdump
- 隧道/供应链/后利用：socat、chisel、trivy、syft、grype、linpeas

VulnClaw 通过 `coop_tool_catalog(query)` 查询路由，再用 `hs_find_tools` 发现 Kali VM 里的实时工具名，最后 `hs_call`/`hs_exec` 或主机侧 `fetch`/`python_execute` 执行。主机侧 127.0.0.1 服务与 Kali VM 网络命名空间不同，路由表已标注 channel。

## 测试

```bash
# 单元测试：状态层 + 编排闭环（假执行器 / 假 Claude）
python3 -m pytest -q 工具/vulnclaw-coop/tests/test_coop_state.py 工具/vulnclaw-coop/tests/test_coop_run.py

# MCP 协议冒烟（需要 vulnclaw venv 里的 mcp 库）
~/.local/venvs/vulnclaw/bin/python 工具/vulnclaw-coop/tests/test_mcp_smoke.py

# 端到端（见上方快速开始）
```

## 注意

- 指针文件 `vulnclaw-output/.coop_active.json` 是单例，带 `pid`/`status` 心跳。启动守卫：指针指向的 run 仍 `running` 且其编排器 pid 存活时，第二个 coop-run 拒绝启动（exit 2，可 `--force` 接管）；前 run 已终态或 pid 已死则自动接管。coop-run 退出（含异常/SIGTERM）时自动清空指针，后续无关 VulnClaw run 的 `coop_*` 工具不会再解析到旧 run。
- run 到达终态（goal_achieved/stopped/error/max_rounds）后，执行器侧写入（claim/update/add/record/note/finish）被拒绝并返回 `not active` 错误；只读视图仍可查历史。损坏的 JSON 状态文件会先保留为 `*.corrupt-<ts>` 再重建。
- `coop_record_finding` 同 title+endpoint 去重时支持 candidate→verified 升级（合并证据与复现步骤），不会把后续确认当重复丢弃。
- VulnClaw 每轮用新的 run name（`<name>-rNN`），通过 `coop` 状态文件继承上一轮 idea/finding，不依赖 VulnClaw 自身跨轮续跑。
- `--resume` 读取已有 run 的 `state.json` / `feedback.json` / 未完成 idea；已 `goal_achieved` 的 run 续跑只重建报告不执行，其他终态 run 续跑会重新激活为 running；如需从干净队列重来，换一个新 `--name`。
- planner/judge 的 idea.target 会被钳制到 mission.target 同主机；Claude 失败降级 heuristic 时 stderr 有醒目告警，错误详情写入 `state.json` 的 `planner_error`/`judge_error`。最终报告区分 `verified_flags` 与 `claimed_flags`。
- Claude 以 `--tools ""` + `--strict-mcp-config` 运行，只返回结构化 JSON，不在规划/判断阶段执行命令。
- 这个系统用于本地练习服务、CTF 靶场和授权测试；目标范围由 mission 的 `scope`/`block_actions` 与 VulnClaw 自身约束共同限制。
