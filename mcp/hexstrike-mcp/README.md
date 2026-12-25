# HexStrike MCP 压缩代理

把 Kali VM 内的 [HexStrike AI](https://github.com/0x4m4/hexstrike-ai)（150 个渗透工具）包一层，
只对外暴露 4 个元工具，避免 150 个工具的 JSON Schema（≈36k tokens）进入每个请求。

| 工具 | 作用 |
|---|---|
| `hs_find_tools` | 在 150 个工具里按关键词检索，拿到工具名与参数 |
| `hs_call` | 调用具名工具（长输出截断到 `HS_MAX_OUTPUT`） |
| `hs_exec` | 在 Kali VM 里跑任意 shell 命令 |
| `hs_health` | HexStrike 服务端健康状态 |

## 拓扑

```
MCP 客户端 --stdio--> proxy.mjs --stdio--> ssh kali-vm hexstrike_mcp --server http://127.0.0.1:8888
```

## 前置

- Kali VM 内已安装并运行 HexStrike server（默认 `127.0.0.1:8888`），见 [`SETUP.md`](../../SETUP.md) §4。
- 主机 SSH 别名 `kali-vm` 可达（`~/.ssh/config`）。

## 环境变量

| 变量 | 默认 | 说明 |
|---|---|---|
| `HS_SSH_HOST` | `kali-vm` | SSH 别名 |
| `HS_SERVER` | `http://127.0.0.1:8888` | HexStrike 服务地址（在 Kali 内解析） |
| `HS_MAX_OUTPUT` | `60000` | 单次工具输出字符上限 |
| `HS_CALL_TIMEOUT_MS` | `900000` | 单次调用超时 |
| `HS_LOG` | `~/.ctf-duo/hexstrike-mcp/proxy.log` | 日志路径 |

无第三方依赖，Node 直接跑：`node proxy.mjs`。接入 VulnClaw 见
[`config/vulnclaw.config.example.yaml`](../../config/vulnclaw.config.example.yaml) 的 `hexstrike` 条目。
