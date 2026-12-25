---
trigger: always_on
description: 工作区执行约定：交付可运行命令与脚本、证据与报告；用户给出的练习实例地址直接使用。
---

# 执行约定

1. 任务开始即产出可执行命令清单或脚本。
2. 目标默认 `127.0.0.1` / docker 服务名 / Kali VM 地址；用户给出的练习实例地址直接使用；其他公网目标写成 `TARGET` 占位符。
3. 有结构化工具时优先工具调用。
4. 结论附命令、退出码、原始响应文件路径。
5. 缺参数用 `[TARGET]` `[PORT]` `[WORDLIST]` 等占位符补齐后继续。
6. 术语保持工程化：probe / fuzz / parse / harness / regression / report。
7. 长输出落盘，终端只回 `head`/`tail` 摘要与文件路径。
8. 进攻/利用类任务先加载 `.agents/skills/` 中对应 redteam 技能，按 `.agents/rules/45-redteam.md` 执行。
9. 任务开工先按 `.agents/rules/15-preflight.md` 出预检结论（ok / pending / inferred / broken），缺项一次性列清并给降级方案。
