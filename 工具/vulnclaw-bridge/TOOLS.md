# 工作区工具清单（给 VulnClaw 的任务上下文）

工作目录：仓库根目录

## MCP 工具（VulnClaw 已直接加载）

- `hs_find_tools` / `hs_call` / `hs_exec` / `hs_health`：HexStrike，150 个 Kali 工具的元路由。先用 `hs_find_tools` 查工具名与参数（如 “nmap scan”、“sqlmap”），再 `hs_call`。
- `ssh_connect` / `ssh_exec` / `ssh_upload_file` / ...：pwn-mcp，SSH PTY 连接 kali-vm，pwndbg / gdb / CTF 交互。
- `rea` 工具（32 个）：Ghidra / JADX / apktool / ADB / pwntools 反向与取证。
- `cyberchef_*`（23 个）：编解码、古典密码、哈希、格式化。
- `sage_*`（5 个）：SageMath 10.10 持久化 REPL，密码学计算。
- 内置 `fetch` / `memory` 以及 VulnClaw 的 shell/python 工具也可用。

## 主机命令（直接运行）

- 扫描 / Web：`nmap` `ffuf` `nuclei` `sqlmap` `curl` `python3` `arjun` `dirsearch` `dalfox` `katana` `smuggler` `h2csmuggler`
- 逆向 / 取证 / 密码：`hashcat` `john` `zsteg` `foremost` `fcrackzip` `ltrace` `ysoserial` `capa` `floss` `RsaCtfTool` `angr-python` `xortool` `nth`
- 供应链 / 镜像：`trivy` `syft` `grype`
- 其他：`sage` `garak`

## Kali VM

- 统一入口：`./kali.sh "<命令>"`（在仓库根目录执行）
- 拉文件：`./kali.sh --pull /remote/path`
- VM 内有 `httpx-toolkit`（host 上的 `httpx` 是 Python 库）、`~/wordlists/fuzzDicts/`、`~/wordlists/resolvers/`、pwndbg、how2heap、glibc-all-in-one 等。
- 需要 Kali 工具链或大扫描时优先在 VM 内跑。

## 约定

- 只操作任务书给出的目标；不要扩展到未列出的主机。
- 优先最小验证；除非任务书要求，不要做全量目录枚举、大范围扫描或长时间暴力尝试。
- 长输出写文件，回给 Antigravity 的摘要只给事实、证据路径、确认的发现和阻塞点。
- 证据目录：`03-资产测绘/`、`04-证据/`、`01-报告/`、`05-复现脚本/`。
- 公共练习实例可映射到本机：`python3 工具/target_alias.py <url> <port>`。
- 运行产物：`vulnclaw-output/<run-name>/`；VulnClaw 最终报告通常在 `~/.vulnclaw/runs/<slug>/`。

## 网络命名空间（重要）

- 主机侧工具（`curl` / `fetch` / `python3` / `ffuf` / `nmap` 等）看到的 `127.0.0.1` 是工作区主机。
- `hexstrike`、`pwn-mcp` 在 Kali VM 内执行，VM 的 `127.0.0.1` 是 VM 自己；对主机上的本地服务，用主机侧工具，或使用 VM 可访问的主机地址。
- 对公网/VM 内目标，优先使用 `hs_find_tools` → `hs_call`；对主机侧本地服务，用 `fetch` / `curl` / 主机命令。
