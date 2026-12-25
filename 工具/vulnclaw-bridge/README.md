# VulnClaw Bridge（Antigravity 智力 + VulnClaw 执行）

本目录把“思考”和“动手”拆开：

- **Antigravity（Helium）**：读题、拆目标、提出假设、写任务书、审查证据、决定下一步、写最终报告。
- **VulnClaw**：执行命令、调用工作区工具（hexstrike / pwn-mcp / rea / cyberchef-mcp / sage-repl / Kali VM / 主机 CLI）、保存证据并生成运行摘要。

## 一、组件

| 文件 / 配置 | 作用 |
|---|---|
| `vulnclaw-run` | 桥接器：接收 target/mode/scope/task，拼装工作区工具清单，调用 `vulnclaw run --non-interactive`，收集摘要并输出 JSON |
| `vulnclaw_summary.py` | 从 run 目录、session JSON 与 state 中提取 facts / findings / tool_calls / final_answer / constraint_violations |
| `TOOLS.md` | 给 VulnClaw 的工作区工具清单（MCP、主机命令、Kali VM、目录约定、网络命名空间） |
| `.agents/rules/40-vulnclaw-delegation.md` | Antigravity 始终加载的分工规则 |
| `.agents/skills/vulnclaw-bridge/SKILL.md` | Antigravity 按需加载的桥接流程 |
| `.agents/agents/vulnclaw-executor.md` | Antigravity 自定义执行代理（只调桥接器，不做下一步决策） |
| `~/.vulnclaw/config.yaml` | VulnClaw 的 MCP 配置：hexstrike（4 元工具 / 150 Kali 工具）、pwn-mcp（47）、rea（32）、cyberchef-mcp（23）、sage-repl（5），以及 fetch/memory |
| `~/.vulnclaw/skills/workspace-tools/SKILL.md` | 同样工具清单，作为 VulnClaw 自定义 skill |

## 二、调用

```bash
cd claude-vulnclaw-workflow

./工具/vulnclaw-bridge/vulnclaw-run TARGET \
  --mode recon|scan|full \
  --scope web|full \
  --task "任务书" \
  --name <run-name> \
  --max-steps 20
```

- `--mode recon` → `--allow-actions recon`
- `--mode scan` → `--allow-actions recon,scan`
- `--mode full` → `--allow-actions recon,scan,exploit,post_exploitation,report`
- 可用 `--allow-actions` / `--block-actions` 覆盖。
- 默认 `--no-resume`（干净开始）；`--resume-run <name>` 精确续跑。
- 默认超时 900s；输出默认 JSON，`--markdown` 输出文本摘要。
- 运行时间通常 1–3 分钟；在 Antigravity 中建议后台启动并等待完成通知。

## 三、读结果

桥接器输出 JSON 的关键字段：

- `ok` / `vulnclaw_exit` / `timed_out` / `duration_sec`
- `run_name` / `mode` / `scope` / `allow_actions`
- `findings`：verified / candidates / total
- `facts`：VulnClaw 确认的事实（最多 12 条）
- `tool_calls`：实际调用的工具、参数摘要、状态
- `final_answer`：VulnClaw 最终汇报（如有）
- `constraint_violations`：被范围/动作限制阻断的操作
- `report_path` / `summary_md` / `summary_json` / `session_json` / `artifacts_dir` / `bridge_log`
- `status_json`：过程状态文件（`vulnclaw-output/<name>.bridge_status.json`）

## 四、常用流程

1. **第一次侦察**：`--mode recon --max-steps 5`，任务书只要求入口/响应头/标题/注释。
2. **加深**：读摘要中的 `facts` / `tool_calls` / `constraint_violations`，写新任务书；需要时 `--resume-run <name>` 或 `--name <new>`。
3. **完整题目**：`--mode full`（按用户/题目要求决定是否允许 exploit）。
4. **报告**：Antigravity 只读 `run_summary.json` / `run_summary.md`，把可复现命令、证据路径与结论写入 `01-报告/`；`report_path` 的完整报告按需读取相关短段落，避免上下文膨胀。

## 五、工具链路验证（2026-12-24）

使用 `vulnclaw run http://127.0.0.1:18088 ...` 的实测（本地 Python HTTP 服务）：

- `hs_find_tools` 查询 `nmap scan` → 返回 `nmap_scan` 等工具。
- `hs_call(name="nmap_scan", arguments={"target":"127.0.0.1","ports":"18088","scan_type":"-sV -Pn"})` → 返回 nmap 结果（说明 HexStrike 在 Kali VM 内执行，`127.0.0.1` 是 VM 自己；主机本地服务应使用 fetch/curl）。
- `hs_exec` 执行 `curl` → 同样显示 VM 与主机网络命名空间差异。
- `fetch` 获取首页 → HTTP 200、Server、标题。
- `cyberchef_bake` 解码 `aGVsbG8=` → `hello`。
- 修复 `From Base64` 参数名（`remove_non_alphabet_chars`）后调用成功。

## 六、注意

- **网络命名空间**：`hexstrike` / `pwn-mcp` 在 Kali VM 内；`fetch` / `curl` / 主机 `nmap` 在工作区主机。对主机 `127.0.0.1` 服务用主机侧工具；对公网/VM 目标用 `hs_*`。
- **工具数量**：VulnClaw 启动时探测 5 个 stdio MCP 服务，共 114 个工具；启动会比默认多几秒，模型上下文更大。若不需要某些工具，可在 `~/.vulnclaw/config.yaml` 里把对应 `enabled` 设为 `false`。
- **HTTP MCP 限制**：VulnClaw 对 `streamable-http` 只做可达性探测，启动时不发现工具（模式显示 `schema-only`）；因此本桥接使用本机 stdio MCP 服务，不使用 magpie 的 HTTP hub。
- **长任务**：桥接器默认 `--no-resume`；运行产物在 `vulnclaw-output/<name>/`，VulnClaw 自身报告在 `~/.vulnclaw/runs/<slug>/`。
- **动作推断**：VulnClaw 可能把写证据文件的 `shell_command`/`python_execute` 推断为 `scan`，在 `--mode recon` 下记为 `constraint_violations`；只读侦察若需要稳定落盘，可用 `--mode scan` 或 `--allow-actions recon,scan`。
- **回滚**：coop 侧适配用 `~/.local/venvs/vulnclaw/bin/python 工具/vulnclaw-coop/install_coop.py --rollback`（恢复最近一次 `.bak-coop-*` 备份）；桥接本身是无状态脚本，删除 `工具/vulnclaw-bridge` 即可。

## 七、测试证据

- 历史测试证据与各次运行产物（`vulnclaw-output/`、`01-报告/`）不入库（见 `.gitignore`）。
- 当前版本的验证记录见根目录 `README.md`：单测、MCP 冒烟、真实端到端回归。

## 八、协作闭环：Claude 规划 + VulnClaw 执行

单次 `vulnclaw-run` 适合「给一份任务书、拿一次结果」。需要持续迭代时用
`工具/vulnclaw-coop/coop-run`：

- Claude 担任 planner/judge（headless `claude -p --bare --tools "" --json-schema ...`），
  负责理解任务、提出 idea、根据证据判断结果；
- VulnClaw 通过 `coop_*` MCP 工具领取 idea、自动调度 HexStrike/主机工具/REA/PWN/
  cyberchef/sage，并把观测、finding、证据路径写回共享状态目录；
- 编排器在每轮结束后把结果交给 Claude 判断，决定继续、补充 idea 或结束，并生成
  `vulnclaw-output/<name>/final_report.md|json`。

安装 VulnClaw 侧适配（MCP 配置 + solve 系统提示 + skill，带备份/回滚）：

```bash
~/.local/venvs/vulnclaw/bin/python 工具/vulnclaw-coop/install_coop.py
```

完整说明与验收步骤见 `工具/vulnclaw-coop/README.md`。
