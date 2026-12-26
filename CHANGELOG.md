# Changelog

本项目遵循 [语义化版本](https://semver.org/lang/zh-CN/)。

## [1.3.0] - 2026-12-26

### 新增
- **经验蒸馏合流（coop-merge）**：coop 链路经 `coop_record_finding` 记录的 verified findings 现在会并入 VulnClaw 的经验蒸馏证据，coop run 也能沉淀知识卡片（此前蒸馏只读内置 session，coop 战果恒产 0 卡）。覆盖两个入口：run 完成态自动蒸馏（`orchestrator.py`）与手动回填 `vulnclaw learn` / REPL `/learn`（`cli/experience_ops.py`）。
  - **run 绑定**：按 run 名推导（`<coop>-rNN` → 兄弟 coop 目录）或 `VULNCLAW_COOP_DIR` 解析，不回退全局指针，避免残留指针/并行 run 跨目标污染。
  - **跨源去重**：finding_id ＋ (title, endpoint) 内容键双去重。
  - **多轮去重（M2）**：蒸馏成功后写 `distilled_findings.json` 标记，后续轮次跳过已蒸馏证据，不再重复调 LLM/产重复卡。
  - **证据回链**：合流证据携带 `coop_run_dir`/`path`，标记记录 lesson_ids，卡片可回溯到 coop `findings.json`。
  - **deadend 学习**：refuted/blocked 的 coop ideas 映射为 failed paths，coop 链路可沉淀失败教训卡。
- **安装器安全加固**：`rollback(sp, home=...)` 参数化用户目录（沙箱调用不触碰真实 `~/.vulnclaw`）；venv 文件回滚前校验补丁标记（pip 升级后拒绝降级）；config/skill 回滚加版本守卫（仅处理仍属 coop 安装的文件）；自愈/升级不再备份已打补丁内容（保护 pristine 回滚基线）；备份同秒冲突加序号。
- **测试**：`test_distill_merge.py`（适配器单测）、`test_installer_safety.py`（安装器安全单测）、`test_orchestrator_merge.py`（venv 集成，7 场景，需 VulnClaw 环境本地跑）。

### 变更
- `install_coop.py` 补丁点 4 → 7：新增 `orchestrator.py` / `cli/experience_ops.py`（coop-merge-v3 块）与 `agent/distiller.py`（coop-distill-mark 块），均带备份/幂等/路径自愈/标记守卫回滚。
- `coop_state.py` 新增蒸馏适配层（`verified_findings_for_distillation` / `coop_failed_paths` / `mark_findings_distilled` / `coop_dir_for_run` 等），只读、永不抛错、有界证据。
- CI 单测矩阵新增 `test_distill_merge.py` 与 `test_installer_safety.py`（Python 3.10 / 3.12）。

## [1.2.0] - 2026-12-25

### 新增
- **`install.sh` Linux 一键安装脚本**：幂等、`--dry-run` 预览、可裁剪（`--no-kali` / `--minimal` / `--no-sage` / `--no-re`）。
  自动装齐系统工具 / Node / uv / Claude Code / VulnClaw / pwn-mcp / rea / cyberchef / SageMath / nuclei，
  生成 VulnClaw MCP 配置并运行 coop 适配；可选用 Vagrant+libvirt 拉起 Kali VM。
- **`kali/Vagrantfile` + `kali/provision.sh`**：Kali VM 定义（`kalilinux/rolling`）与 VM 内 HexStrike 安装 + systemd 自启。

### 变更
- README 快速开始新增「一键安装」方式与参数表；仓库结构补 `install.sh` / `kali/`。
- SETUP.md 顶部指向 `install.sh` 自动化入口。

## [1.1.0] - 2026-12-25

### 新增
- **核心执行链可复现**：入库 `mcp/hexstrike-mcp/`（HexStrike 压缩代理）、`mcp/rea-mcp/`（REA 白名单代理 + 工具白名单）、`mcp/pwn-mcp/`（ctf-debugger 源码，路径无关启动器）。
- `config/vulnclaw.config.example.yaml`：VulnClaw MCP 配置模板（含占位符与网络命名空间说明）。
- `SETUP.md`：从零搭建完整环境的分步指南，含依赖分级（必需/推荐/可选）与降级路径、troubleshooting。
- `requirements-dev.txt` 与 GitHub Actions CI（Python 3.10 / 3.12 跑 coop 单测）。
- `CHANGELOG.md`。

### 变更
- README 增加「现状与限制」诚实声明，测试徽章改为 CI 实时状态，补充 setup 入口与 `mcp/`、`config/` 结构。
- 脱敏入库代码中的私有环境引用（DSH / 个人路径）。

## [1.0.0] - 2026-12-25

### 新增
- 首个公开版本：coop 协作编排器、单次桥接、25 个技能 + 5 条规则、上下文治理与 Retest 闸门工具、Kali VM 入口、fixtures 与单元测试。
- GPL-3.0 许可证。
