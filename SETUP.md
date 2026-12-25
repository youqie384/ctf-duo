# CTF Duo  setup 指南

本指南带你从零搭起 CTF Duo 的完整执行环境。**先读「现状与依赖分级」**，按需取舍——不是所有组件都必须装。

> 🚀 **想省事？** 仓库根目录的 [`install.sh`](install.sh) 把下面大部分步骤自动化了（幂等、可 `--dry-run`、可 `--no-kali` / `--minimal` 裁剪）。
> 本指南用于理解每一步、排查问题，或手动搭建脚本未覆盖的部分。

> 架构回顾：Claude（规划/判断）↔ 共享控制面 ↔ VulnClaw（执行器）。VulnClaw 通过 MCP 调度工具；
> 其中 **hexstrike / pwn-mcp 在 Kali VM 内执行**，其余多在主机。VM 的 `127.0.0.1` 是 VM 自己，主机本地服务要用主机侧工具。

---

## 0. 现状与依赖分级

| 组件 | 来源 | 必需性 | 不装的后果 |
|---|---|---|---|
| **VulnClaw** | PyPI 公开（`Netw0rkNoob/VulnClaw`，MIT） | 🔴 必需 | 没有执行器，整条链跑不起来 |
| **coop 编排器 + 控制面** | 本仓库 | 🔴 必需 | —（已含） |
| **Claude Code CLI** | Anthropic（需账号/API） | 🟡 默认需要 | 可用 `--planner heuristic --judge heuristic` 兜底，无需 Claude |
| **fetch / memory MCP** | 公开（uvx / npx） | 🟢 推荐 | 少基础 HTTP/记忆能力 |
| **HexStrike + Kali VM** | 公开（`0x4m4/hexstrike-ai`）+ 自建 VM | 🟡 Web/红队核心 | Web/网络扫描能力大幅受限 |
| **pwn-mcp (ctf-debugger)** | 本仓库 `mcp/pwn-mcp/` | 🟡 Pwn 题需要 | 无法自动 GDB/堆调试 |
| **rea-agents + 代理** | npm 公开（`morluto/rea`）+ 本仓库代理 | 🟡 逆向题需要 | 无法自动逆向 |
| **cyberchef-mcp / mcp-sage** | 公开（npm / PyPI） | 🟢 密码/杂项推荐 | 少编解码与数学计算 |
| **redteam 工具二进制** | 各自公开项目 | 🟢 技能可选 | 相关技能命令需自行替换路径 |

**最小可跑**：VulnClaw + coop + fetch + heuristic 脑 + 本地 fixture，即可验证闭环（见 §9）。
**完整 Web/红队**：再加 Kali VM + HexStrike。
**Pwn / 逆向 / 密码**：按需加 pwn-mcp / rea / cyberchef / sage。

---

## 1. 安装 VulnClaw（执行器）

```bash
python3 -m venv ~/.local/venvs/vulnclaw
~/.local/venvs/vulnclaw/bin/pip install vulnclaw
~/.local/venvs/vulnclaw/bin/vulnclaw --help   # 首次运行会生成 ~/.vulnclaw/config.yaml
```

> 需要 Python ≥ 3.10。VulnClaw 自带 `mcp` 依赖，coop MCP 复用它。

## 2. Claude Code（规划/判断脑，可选）

安装 Claude Code CLI 并登录（需 Anthropic 账号）。`coop-run` 默认用 `claude -p --bare --tools "" --json-schema` 调用它。

**没有 Claude 也能跑**：用确定性兜底脑

```bash
./工具/vulnclaw-coop/coop-run <TARGET> --planner heuristic --judge heuristic ...
```

## 3. Kali VM（Web/红队/Pwn 的执行环境）

用 libvirt 建一台 Kali VM，并配置 SSH 别名 `kali-vm`：

```bash
# ~/.ssh/config 增加（按你的 VM 实际 IP/用户/密钥改）
Host kali-vm
    HostName 192.168.122.x
    User kali
    IdentityFile ~/.ssh/id_ed25519_kali
```

仓库的 `kali.sh` 顶部有 MAC / 域名 / 用户等示例值，按你的 VM 修改；它会自动开机、解析 IP、同步 SSH 配置。

```bash
./kali.sh --status     # 验证：开机、IP、SSH 可达
```

> 建议 VM 内备齐：`~/wordlists/`（fuzzDicts / resolvers）、pwndbg、glibc-all-in-one、`httpx-toolkit`（注意 projectdiscovery 版叫 `httpx-toolkit`，不是 Python 的 `httpx`）。

## 4. HexStrike（Kali VM 内的 150 工具服务器）

在 **Kali VM 内**安装并运行 HexStrike AI（官方仓库 <https://github.com/0x4m4/hexstrike-ai>，以官方 README 为准）：

```bash
# 在 Kali VM 内（示意，具体以官方 README 为准）
git clone https://github.com/0x4m4/hexstrike-ai.git
cd hexstrike-ai
pip install -r requirements.txt
python3 hexstrike_server.py        # 默认监听 127.0.0.1:8888
```

主机侧通过本仓库的压缩代理 `mcp/hexstrike-mcp/proxy.mjs` 接入：它 SSH 进 `kali-vm` 调 `hexstrike_mcp --server http://127.0.0.1:8888`，只对外暴露 4 个元工具（`hs_find_tools` / `hs_call` / `hs_exec` / `hs_health`），避免 150 个工具的 schema 撑爆上下文。

验证（主机）：

```bash
ssh kali-vm 'curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:8888'   # 服务在跑
```

## 5. 主机基础 MCP（fetch / memory / cyberchef / sage）

```bash
# uv / uvx（fetch、sage 用）
curl -LsSf https://astral.sh/uv/install.sh | sh
# Node.js >= 20（memory、cyberchef、两个代理用）
# 按需安装 node / npx

uvx mcp-server-fetch --help          # 验证 fetch
npx -y @modelcontextprotocol/server-memory   # 验证 memory
npx -y cyberchef-mcp                 # 验证 cyberchef
uvx mcp-sage --help                  # 验证 sage（需系统装有 SageMath）
```

## 6. pwn-mcp / ctf-debugger（Pwn 调试）

源码已含在 `mcp/pwn-mcp/`：

```bash
cd mcp/pwn-mcp
python3 -m venv .venv
.venv/bin/pip install -e .           # 依赖 mcp、paramiko
PWN_SSH_HOST=kali-vm ./run.sh        # 验证启动（SSH 到靶机操控 GDB）
```

`run.sh` 路径无关，自动用 `./.venv`，也可用 `PWN_PYTHON` 指定解释器。靶机侧需有 GDB；堆分析依赖 `remote_scripts/heap_logger.py`（会自动上传）。

## 7. rea-agents（逆向）+ 可选引擎

```bash
npm install -g rea-agents            # 提供 `rea` 命令
rea mcp doctor                       # 期望 healthy: true，229 tools
```

本仓库 `mcp/rea-mcp/proxy.mjs` 做白名单过滤（默认 32 个工具）。原生反编译/APK 等能力按需配引擎（环境变量）：

| 能力 | 需要的引擎 / 环境变量 |
|---|---|
| 原生反编译/伪代码 | Ghidra → `GHIDRA_INSTALL_DIR` |
| ELF 布局/崩溃 | pwntools venv → `REA_PWNTOOLS_PYTHON` |
| APK 反编译 | JDK + jadx-headless-mcp / apktool → `REA_JADX_MCP_JAR` / `REA_APKTOOL_COMMAND` |
| ADB 设备 | adb → `REA_ADB_PATH` |

缺引擎时相关工具返回 `provider_missing`，不会静默降级。详见 [`mcp/rea-mcp/README.md`](mcp/rea-mcp/README.md)。

## 8. 配置 VulnClaw MCP

把 [`config/vulnclaw.config.example.yaml`](config/vulnclaw.config.example.yaml) 里需要的 server 合并进 `~/.vulnclaw/config.yaml`，替换占位符：

- `<REPO>` → 仓库克隆路径
- `<VENV_PY>` → VulnClaw venv 的 python
- `<NODE>` → node 路径

只装了一部分组件？把对应 server 的 `enabled` 设为 `false` 即可，VulnClaw 启动时只探测启用的服务。

## 9. 安装 coop 适配 + 验证闭环

```bash
# 给 VulnClaw 打 coop 补丁 + 写 coop MCP 配置 + 装执行器 skill（带备份/回滚）
~/.local/venvs/vulnclaw/bin/python 工具/vulnclaw-coop/install_coop.py

# 单元测试（无需任何外部服务）
python3 -m pytest -q 工具/vulnclaw-coop/tests/test_coop_state.py 工具/vulnclaw-coop/tests/test_coop_run.py

# 本地 fixture 端到端（仅 127.0.0.1）
python3 工具/vulnclaw-coop/fixtures/vuln_calc_server.py --port 18091 &
./工具/vulnclaw-coop/coop-run http://127.0.0.1:18091/ \
  --goal "读取 /tmp/vulnclaw-coop-flag-18091.txt 并给出其中的 flag" \
  --task "本地 Calc Lab 练习服务；确认漏洞并读取 flag" \
  --name coop-1 --max-rounds 2 --max-steps 25 --timeout 600
```

成功标志：`vulnclaw-output/coop-1/final_report.json` 里 `goal_achieved=true`，flag 在证据里。

回滚 coop 适配：`~/.local/venvs/vulnclaw/bin/python 工具/vulnclaw-coop/install_coop.py --rollback`。

## 10. redteam 工具（技能可选增强）

`.agents/skills/` 的部分技能引用 `$DSH_HOME` / `~/.dsh/redteam/toolkit/` 下的二进制（fscan / gogo / frp / chisel / suo5 / naabu / dnsx / subfinder / ksubdomain 等）。这些是各自公开项目，按本机实际路径安装并替换技能里的路径即可；不装不影响 coop 主链路。`fofa-recon` 需环境变量 `FOFA_KEY`，`vps-reverse-shell` 需你自己的公网 VPS（`REDTEAM_VPS_HOST` / `REDTEAM_VPS_KEY`）。

---

##  troubleshooting

| 现象 | 排查 |
|---|---|
| `coop_*` 工具找不到 | 确认 `install_coop.py` 跑过；`~/.vulnclaw/config.yaml` 有 `coop` 且 `enabled: true` |
| coop MCP 启动失败 | 必须用 VulnClaw venv 的 python（系统 python3 无 `mcp` 库） |
| hexstrike 连不上 | `./kali.sh --status` 看 VM/SSH；VM 内 `curl :8888` 看 HexStrike server；`HS_SSH_HOST` 别名是否正确 |
| 主机 `127.0.0.1` 服务打不到 | hexstrike/pwn-mcp 在 VM 内，VM 的 localhost 是 VM 自己；主机服务用 fetch/主机命令 |
| `httpx` 报 Unknown scheme | 本机 `all_proxy=socks://...` 干扰；VulnClaw 垫片已 unset ALL_PROXY/all_proxy |
| `httpx` 命令不对 | projectdiscovery 版叫 `httpx-toolkit`；Python 库才是 `httpx` |
| rea 工具 `provider_missing` | 按 §7 配对应引擎环境变量 |
| 指针被占用拒绝启动 | 上一个 coop run 仍在跑；等待、换 `--name`，或 `--force` 接管 |

## 授权提醒

所有进攻性能力仅用于**已授权目标**与 CTF/练习环境。请遵守当地法律与平台规则。
