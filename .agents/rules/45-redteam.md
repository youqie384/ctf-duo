---
trigger: always_on
description: 红队进攻技能与工具链的使用方式（授权范围内）。
---

# 红队技能与工具链

目标范围按 `20-lab-authorization.md`；范围内允许完整进攻链，不再限制只读或合成数据。

## 技能

- 23 个 redteam 技能位于 `.agents/skills/<name>/SKILL.md`（复制自 `~/.dsh/redteam/skills/`，可用 `skill` 工具按名加载）。
- 角色链与对应技能：
  - `recon`：passive-recon、fofa-recon、recon-pipeline、active-scan、web-fingerprint、asset-correlation、browser-automation、kimi-webbridge
  - `vuln-scan`：nuclei-scan、dir-bruteforce、cn-proxy-pool
  - `exploit`：unauth-exploit、credential-attack、webshell-toolkit、shell-handler、vps-reverse-shell
  - `internal`：fscan-intranet、gogo-intranet、lateral-movement、chisel-tunnel、frp-tunnel、suo5-tunnel
  - `plan`：redteam-setup
- 先加载与当前阶段匹配的技能再动手，不凭空手搓命令；技能内的限速、停手、脱敏纪律照做。

## 工具

- 二进制：`~/.dsh/redteam/toolkit/`（宿主机 shim 转发到 Kali VM；完整清单 `~/.dsh/redteam/toolkit/清单.md`，含 fscan / gogo / suo5 / frp / chisel / naabu / dnsx / subfinder / ksubdomain / dirsearch 等）。
- 配置：`~/.dsh/redteam/config.json`（二进制路径、`FOFA_KEY`、`REDTEAM_VPS_*`）。
- VM 入口：`./kali.sh`；传文件 `./kali.sh -f <本地文件>`，拉回用 `./kali.sh --pull`。
- 预检：开工前确认所需二进制与环境变量；缺项一次性列清，给降级路径（例：FOFA 不可用 → crt.sh / 被动 DNS / subfinder+dnsx）。

## 记录

- 红队预设会话用 `redteam_*` 工具落库（资产、证据、漏洞、得分）。
- 普通会话没有 `redteam_*` 工具时：资产写 `03-资产测绘/`（配 `工具/state-summary.py`），原始回显写 `04-证据/`，复现脚本写 `05-复现脚本/`，报告带命令、退出码、证据指针。
- 凭据 / Cookie / 会话 / 回显只落 `04-证据/` 或 `runs/`，提交稿前先脱敏；不导出真实客户/员工数据，不触发短信/邮件发送。
