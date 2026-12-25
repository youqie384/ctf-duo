---
trigger: always_on
description: 任务开工预检：四态结论、缺项降级。
---

# 开工预检

每个任务开工先给出预检结论，统一四态：`ok` / `pending`（待补） / `inferred`（有间接证据） / `broken` 或 `blocked`（已确认阻塞）。

## 检查项

| 检查 | 命令 / 位置 |
|---|---|
| Kali VM | `./kali.sh --status`（开机、IP、SSH 可达） |
| 桥接器 | `工具/vulnclaw-bridge/vulnclaw-run` 存在且可执行；`vulnclaw-output/` 可写 |
| 实例映射 | `*.env.ctf2.wetolink.com` 先 `python3 工具/target_alias.py <URL> <port>`；已有映射查 `~/.gemini/ctf2-autoalias.json` |
| 基础工具 | 宿主或 VM：nmap / ffuf / httpx-toolkit / nuclei / sqlmap / curl / python3 |
| redteam 工具 | `~/.dsh/redteam/toolkit/`、`~/.dsh/redteam/config.json` |
| 字典/模板 | VM `~/wordlists/`、`~/.local/nuclei-templates` |
| redteam 变量 | `FOFA_KEY`、`REDTEAM_VPS_HOST`、`REDTEAM_VPS_KEY` |

- 缺项一次性列清 What / Why / Where，不要逐个追问；补不齐时给出降级方案（例：FOFA 不可用 → crt.sh / 被动 DNS / subfinder+dnsx；无 VPS → 先做不需落地的成果并在报告写限制）。

## 输出

任务书与报告"前置条件"（或 `03-资产测绘/STATE.md` 顶部）写一段预检结论：

- `ok`：可开工
- `pending`：缺 X，降级为 Y 后开工
- `broken` / `blocked`：缺 Y，需用户提供（列明要什么、为什么、给到哪）

## 验收探针

链路"已生效"要用可回显标记验证（参考 `01-报告/Skill触发自检.md`），不假设已经生效：技能是否加载、桥接器是否可达、目标映射是否指对实例，都以实际回显为准。
