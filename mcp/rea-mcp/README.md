# REA MCP 白名单代理

REA = [rea-agents](https://www.npmjs.com/package/rea-agents)（本地逆向工程 MCP 服务器，`npm i -g rea-agents`）。
本目录是把它接进 VulnClaw / 任意 MCP 客户端的适配层：一个只做白名单过滤的 stdio 代理。

## 为什么有代理

`rea --mcp` 会声明 **229 个工具**，完整目录约 350 KB（≈75k tokens）。
多数 MCP 客户端不支持延迟加载，这些 JSON Schema 会进入**每个**请求。
`proxy.mjs` 只保留 `tools.json` 里的工具（当前 32 个，≈63 KB，约 15k tokens），大幅降低上下文开销。

代理不实现协议细节：客户端发什么就转什么，只在 `tools/list` 的**响应**里过滤 `result.tools`。
因此无论客户端协商 `2026-07-28`（`server/discover` + `subscriptions/listen`）还是早期的 `initialize`，都不受影响。

## 文件

| 文件 | 作用 |
|---|---|
| `proxy.mjs` | 白名单代理，无第三方依赖，Node 直接跑 |
| `tools.json` | 暴露给客户端的工具名列表；改它就能增减工具 |
| `proxy.log` | 代理与 REA 的握手/退出记录（运行时生成），排查断连看这里 |

## 环境变量

| 变量 | 默认 | 说明 |
|---|---|---|
| `REA_BIN` | `rea` | rea 可执行文件路径 |
| `REA_ARGS` | `--mcp` | 传给 rea 的参数 |
| `REA_ALLOWLIST` | 同目录 `tools.json` | 白名单文件路径 |
| `REA_PROXY_LOG` | 同目录 `proxy.log` | 调试日志；设为 `off` 关闭 |

REA 的部分分析器还依赖外部引擎，可用环境变量提供（见下「能力边界」）：
`GHIDRA_INSTALL_DIR`、`REA_JADX_MCP_JAR`、`REA_APKTOOL_COMMAND`、`REA_ADB_PATH`、`REA_PWNTOOLS_PYTHON`。

## 改白名单

1. 编辑 `tools.json`，按 REA 的原始工具名增删（`rea --help` 或 `rea mcp doctor` 可看全量清单）。
2. 重启 MCP 客户端（或重新加载配置）。
3. 看 `proxy.log` 里有没有 `allowlist names not offered by rea: ...`——写错名字会在这里点名。

想全量暴露 229 个工具：在 VulnClaw 配置里把 `command` 直接设为 `rea`、`args` 设为 `["--mcp"]`（绕过代理），或把 `tools.json` 填全。

## 排查

- 连接状态：让 agent 调 `binary_session`，`server_identity` 里能看到 `negotiated_protocol_version`、客户端名、REA 的 package 版本。
- REA 自检：`rea mcp doctor`（期望 healthy: true，229 tools）。
- 代理单独试：`echo` 一条 initialize 进 `node proxy.mjs`，或用任何 MCP 客户端连它。
- `proxy.log` 每个进程一行 `start ...`；客户端断开时写 `client stdin ended`。

## 能力边界

REA 的静态能力开箱即用，部分分析器依赖外部引擎：

| 能力 | 状态 |
|---|---|
| 静态格式检查（Go/Rust/PE/ELF/Mach-O/IL2CPP/BEAM/pyc/GGUF…） | 可用，内置 |
| .NET 程序集元数据 | 可用，内置 |
| JavaScript / Electron 静态分析 | 可用 |
| 浏览器 CDP 观察、截图、场景 | 可用（需 Chrome 系） |
| SQLite、HAR/SAZ/qlog 抓包检查 | 可用 |
| APK 签名、Flutter 识别 | 可用（纯静态） |
| 原生二进制反编译/伪代码 | 需要 Ghidra / Hopper / IDA（`GHIDRA_INSTALL_DIR`） |
| ELF 布局、崩溃记录 | 需要 pwntools（`REA_PWNTOOLS_PYTHON`） |
| APK 反编译、apktool 资源 | 需要 JDK + jadx-headless-mcp / apktool |
| 固件、pcap 字段、WASM | 需要 binwalk/unblob、tshark、WABT |
| ADB 设备 | 需要 adb（`REA_ADB_PATH`） |

缺引擎时工具会返回 `provider_missing` / `not_configured` 并附带补救说明，不会静默降级。

## 在 CTF Duo 中接入

见仓库根目录 [`config/vulnclaw.config.example.yaml`](../../config/vulnclaw.config.example.yaml) 的 `rea` 条目，
以及 [`SETUP.md`](../../SETUP.md)。`tool_timeout` 建议设大（如 600000ms），因为大目标分析会超过默认 60 秒。
