# Changelog

本项目遵循 [语义化版本](https://semver.org/lang/zh-CN/)。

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
