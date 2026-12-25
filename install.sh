#!/usr/bin/env bash
# ============================================================================
# CTF Duo — Linux 一键安装脚本
# ----------------------------------------------------------------------------
# 目标：在 Debian/Ubuntu（主）及 Fedora/Arch（尽力）上，一次装齐 CTF Duo 运行所需：
#   系统工具 / Node / uv / Claude Code / VulnClaw / pwn-mcp / rea / cyberchef /
#   sage(可选) / nuclei 等，并可选用 Vagrant+libvirt 拉起 Kali VM 并装好 HexStrike。
#
# 用法：
#   ./install.sh                 # 完整安装（含 Kali VM，若 KVM 可用）
#   ./install.sh --no-kali       # 跳过 Kali VM（仅主机侧）
#   ./install.sh --minimal       # 最小闭环：VulnClaw+coop+fetch+node+uv
#   ./install.sh --no-sage       # 跳过 SageMath（体积大）
#   ./install.sh --dry-run       # 只打印将执行的动作，不实际安装
#   ./install.sh --help
#
# 说明：Claude Code 登录、Kali 的 KVM 硬件虚拟化无法全自动，脚本会在结尾提示。
# 幂等：已安装的组件会跳过。需 sudo 装系统包。
# ============================================================================
set -euo pipefail

# ── 默认配置 ────────────────────────────────────────────────────────────────
REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV_DIR="${CTF_DUO_VENV:-$HOME/.local/venvs/vulnclaw}"
KALI_DIR="${CTF_DUO_KALI_DIR:-$HOME/.ctf-duo/kali-vm}"
NODE_MIN_MAJOR=20
WITH_KALI=1; WITH_SAGE=1; WITH_RE=1; MINIMAL=0; DRY_RUN=0; ASSUME_YES=0; KALI_DONE=0
LOG_FILE="${CTF_DUO_LOG:-$HOME/.ctf-duo/install.log}"
PKG=""   # apt / dnf / pacman

# ── 日志 ────────────────────────────────────────────────────────────────────
if [[ -t 1 ]]; then C_G=$'\e[32m'; C_Y=$'\e[33m'; C_R=$'\e[31m'; C_B=$'\e[36m'; C_0=$'\e[0m';
else C_G=""; C_Y=""; C_R=""; C_B=""; C_0=""; fi
mkdir -p "$(dirname "$LOG_FILE")" 2>/dev/null || true
_log() { printf '%s\n' "$*" | tee -a "$LOG_FILE" >&2; }
info() { _log "${C_B}[info]${C_0} $*"; }
ok()   { _log "${C_G}[ ok ]${C_0} $*"; }
warn() { _log "${C_Y}[warn]${C_0} $*"; }
err()  { _log "${C_R}[err ]${C_0} $*"; }
die()  { err "$*"; exit 1; }
step() { _log ""; _log "${C_B}==== $* ====${C_0}"; }

# dry-run 感知的执行器
run() {
  if [[ "$DRY_RUN" == 1 ]]; then _log "${C_Y}[dry ]${C_0} $*"; return 0; fi
  _log "\$ $*"; "$@"
}
have() { command -v "$1" >/dev/null 2>&1; }

usage() { sed -n '2,20p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 0; }

# ── 参数 ────────────────────────────────────────────────────────────────────
while [[ $# -gt 0 ]]; do
  case "$1" in
    --no-kali) WITH_KALI=0; shift ;;
    --no-sage) WITH_SAGE=0; shift ;;
    --no-re)   WITH_RE=0; shift ;;
    --minimal) MINIMAL=1; WITH_KALI=0; WITH_SAGE=0; WITH_RE=0; shift ;;
    --dry-run) DRY_RUN=1; shift ;;
    -y|--yes)  ASSUME_YES=1; shift ;;
    -h|--help) usage ;;
    *) die "未知参数：$1（--help 查看用法）" ;;
  esac
done

# ── 预检 ────────────────────────────────────────────────────────────────────
preflight() {
  step "预检"
  [[ "$(uname -s)" == Linux ]] || die "仅支持 Linux。"
  ARCH="$(uname -m)"; [[ "$ARCH" == x86_64 ]] || warn "架构 $ARCH：部分二进制按 amd64 下载，可能需手动调整。"
  if have apt-get; then PKG=apt; elif have dnf; then PKG=dnf; elif have pacman; then PKG=pacman;
  else die "未识别的包管理器（需 apt/dnf/pacman）。"; fi
  info "包管理器：$PKG；仓库目录：$REPO_DIR"
  if [[ "$DRY_RUN" == 0 ]]; then
    have sudo || die "需要 sudo 安装系统包。"
    sudo -v || die "sudo 验证失败。"
  fi
  if ! curl -fsS --max-time 10 https://api.github.com >/dev/null 2>&1; then
    warn "访问 GitHub 受限，下载类步骤可能失败（检查网络/代理）。"
  fi
  [[ -f "$REPO_DIR/工具/vulnclaw-coop/install_coop.py" ]] || die "请在 ctf-duo 仓库根目录运行本脚本。"
}

# 包安装抽象
pkg_install() {
  [[ $# -gt 0 ]] || return 0
  case "$PKG" in
    apt)    run sudo apt-get install -y "$@" ;;
    dnf)    run sudo dnf install -y "$@" ;;
    pacman) run sudo pacman -S --noconfirm --needed "$@" ;;
  esac
}
apt_update() { [[ "$PKG" == apt ]] && run sudo apt-get update -y || true; }

# ── 系统基础包 ──────────────────────────────────────────────────────────────
install_base() {
  step "系统基础包"
  apt_update
  case "$PKG" in
    apt) pkg_install python3 python3-venv python3-pip git curl wget jq unzip ca-certificates \
                       build-essential pkg-config openssh-client ;;
    dnf) pkg_install python3 python3-pip git curl wget jq unzip ca-certificates \
                     gcc gcc-c++ make openssh-clients ;;
    pacman) pkg_install python python-pip git curl wget jq unzip ca-certificates \
                        base-devel openssh ;;
  esac
}

# ── 安全工具（主机侧，apt 优先）─────────────────────────────────────────────
install_sec_tools() {
  step "主机安全工具"
  case "$PKG" in
    apt) pkg_install nmap ffuf sqlmap dirb hydra john binwalk foremost steghide \
                     exiftool tshark tcpdump socat netcat-openbsd ltrace ;;
    dnf) pkg_install nmap hydra john binwalk foremost socat nmap-ncat ltrace || true ;;
    pacman) pkg_install nmap hydra john binwalk foremost socat openbsd-netcat ltrace || true ;;
  esac
  install_nuclei
}

install_nuclei() {
  if have nuclei; then ok "nuclei 已存在：$(nuclei -version 2>&1 | head -1)"; return 0; fi
  info "下载 nuclei（projectdiscovery）"
  local ver url tmp
  ver="$(curl -fsS https://api.github.com/repos/projectdiscovery/nuclei/releases/latest | jq -r .tag_name)"
  url="https://github.com/projectdiscovery/nuclei/releases/download/${ver}/nuclei_${ver#v}_linux_amd64.zip"
  tmp="$(mktemp -d)"
  run curl -fsSL -o "$tmp/nuclei.zip" "$url"
  run unzip -o "$tmp/nuclei.zip" -d "$tmp"
  run sudo install -m 0755 "$tmp/nuclei" /usr/local/bin/nuclei
  rm -rf "$tmp"
}

# ── Node.js ─────────────────────────────────────────────────────────────────
install_node() {
  step "Node.js (>= $NODE_MIN_MAJOR)"
  if have node; then
    local maj; maj="$(node -p 'process.versions.node.split(".")[0]')"
    if (( maj >= NODE_MIN_MAJOR )); then ok "node 已满足：$(node --version)"; return 0; fi
    warn "node $(node --version) 过旧，尝试升级。"
  fi
  case "$PKG" in
    apt)
      run curl -fsSL https://deb.nodesource.com/setup_22.x -o /tmp/nodesource.sh
      run sudo -E bash /tmp/nodesource.sh
      pkg_install nodejs ;;
    dnf) pkg_install nodejs npm ;;
    pacman) pkg_install nodejs npm ;;
  esac
  have npm || die "npm 安装失败。"
}

# ── uv / uvx ────────────────────────────────────────────────────────────────
install_uv() {
  step "uv / uvx"
  if have uv; then ok "uv 已存在：$(uv --version)"; return 0; fi
  run curl -LsSf https://astral.sh/uv/install.sh -o /tmp/uv-install.sh
  run sh /tmp/uv-install.sh
  export PATH="$HOME/.local/bin:$PATH"
  have uv || warn "uv 装好但不在 PATH；重开 shell 或 source ~/.bashrc。"
}

# ── Claude Code ─────────────────────────────────────────────────────────────
install_claude() {
  step "Claude Code CLI"
  if have claude; then ok "claude 已存在：$(claude --version 2>/dev/null | head -1)"; return 0; fi
  run npm install -g @anthropic-ai/claude-code
  have claude && ok "Claude Code 已装（需手动登录：运行 claude）" || warn "claude 未在 PATH。"
}

# ── VulnClaw ────────────────────────────────────────────────────────────────
install_vulnclaw() {
  step "VulnClaw 执行器（venv: $VENV_DIR）"
  if [[ ! -x "$VENV_DIR/bin/python" ]]; then
    run python3 -m venv "$VENV_DIR"
  fi
  run "$VENV_DIR/bin/pip" install --upgrade pip
  run "$VENV_DIR/bin/pip" install vulnclaw
  ok "VulnClaw：$("$VENV_DIR/bin/python" -c 'import vulnclaw,importlib.metadata as m; print(m.version("vulnclaw"))' 2>/dev/null || echo installed)"
}

# ── pwn-mcp ─────────────────────────────────────────────────────────────────
install_pwn_mcp() {
  step "pwn-mcp / ctf-debugger"
  local d="$REPO_DIR/mcp/pwn-mcp"
  [[ -d "$d" ]] || { warn "缺 $d，跳过。"; return 0; }
  if [[ ! -x "$d/.venv/bin/python" ]]; then run python3 -m venv "$d/.venv"; fi
  run "$d/.venv/bin/pip" install --upgrade pip
  run "$d/.venv/bin/pip" install -e "$d"
  ok "pwn-mcp 就绪（$d/run.sh）"
}

# ── rea / cyberchef ─────────────────────────────────────────────────────────
install_re() {
  step "rea-agents / cyberchef-mcp"
  run npm install -g rea-agents cyberchef-mcp
  have rea && ok "rea：$(rea --version 2>/dev/null | head -1 || echo installed)" || warn "rea 未在 PATH。"
}

# ── SageMath（可选，体积大）─────────────────────────────────────────────────
install_sage() {
  step "SageMath（可选）"
  if have sage; then ok "sage 已存在"; return 0; fi
  case "$PKG" in
    apt) pkg_install sagemath ;;
    dnf) pkg_install sagemath ;;
    pacman) pkg_install sagemath ;;
  esac
}

# ── Kali VM（Vagrant + libvirt）─────────────────────────────────────────────
install_kali() {
  step "Kali VM（Vagrant + libvirt）"
  if [[ ! -e /dev/kvm ]]; then
    warn "无 /dev/kvm（硬件虚拟化未启用）。跳过 Kali VM；可用 --no-kali 显式跳过。"
    return 0
  fi
  case "$PKG" in
    apt) pkg_install vagrant libvirt-daemon-system libvirt-clients qemu-system-x86 \
                     virtinst bridge-utils libvirt-dev ruby-dev ;;
    dnf) pkg_install vagrant libvirt qemu-kvm virt-install libvirt-devel ruby-devel ;;
    pacman) pkg_install vagrant libvirt qemu-full virt-install libvirt ruby ;;
  esac
  have vagrant || { [[ "$DRY_RUN" == 1 ]] && info "dry-run：未实际安装 vagrant，跳过后续。" || warn "vagrant 安装失败，跳过 Kali VM。"; return 0; }
  run sudo systemctl enable --now libvirtd 2>/dev/null || true
  if ! vagrant plugin list 2>/dev/null | grep -q vagrant-libvirt; then
    run vagrant plugin install vagrant-libvirt
  fi
  mkdir -p "$KALI_DIR"
  if [[ ! -f "$KALI_DIR/Vagrantfile" ]]; then
    run cp "$REPO_DIR/kali/Vagrantfile" "$KALI_DIR/Vagrantfile"
    run cp "$REPO_DIR/kali/provision.sh" "$KALI_DIR/provision.sh"
  fi
  info "在 $KALI_DIR 启动 Kali（首次会下载镜像，耗时较长）"
  ( cd "$KALI_DIR" && run vagrant up --provider=libvirt ) || { warn "vagrant up 失败；见 $KALI_DIR。"; return 0; }
  setup_kali_ssh_alias
  KALI_DONE=1
  ok "Kali VM 就绪（HexStrike 由 provision.sh 安装）"
}

setup_kali_ssh_alias() {
  local ip
  ip="$(cd "$KALI_DIR" && vagrant ssh-config 2>/dev/null | awk '/HostName/{print $2}')"
  [[ -n "$ip" ]] || { warn "未取得 Kali IP，跳过 SSH 别名。"; return 0; }
  local key; key="$(cd "$KALI_DIR" && vagrant ssh-config 2>/dev/null | awk '/IdentityFile/{print $2}')"
  local user; user="$(cd "$KALI_DIR" && vagrant ssh-config 2>/dev/null | awk '/User /{print $2}')"
  if ! grep -q "^Host kali-vm$" "$HOME/.ssh/config" 2>/dev/null; then
    run mkdir -p "$HOME/.ssh"
    if [[ "$DRY_RUN" == 0 ]]; then
      cat >> "$HOME/.ssh/config" <<EOF

Host kali-vm
    HostName $ip
    User ${user:-vagrant}
    IdentityFile ${key:-~/.ssh/id_ed25519_kali}
    StrictHostKeyChecking no
EOF
      chmod 600 "$HOME/.ssh/config"
    fi
    ok "已写入 SSH 别名 kali-vm -> $ip"
  fi
}

# ── 生成 VulnClaw 配置 ──────────────────────────────────────────────────────
generate_config() {
  step "生成 VulnClaw MCP 配置"
  local tpl="$REPO_DIR/config/vulnclaw.config.example.yaml"
  local dst="$HOME/.vulnclaw/config.yaml"
  local node_bin; node_bin="$(command -v node || echo /usr/bin/node)"
  [[ -f "$tpl" ]] || { warn "缺配置模板，跳过。"; return 0; }
  run mkdir -p "$HOME/.vulnclaw"
  if [[ -f "$dst" ]]; then
    run cp "$dst" "$dst.bak-$(date +%Y%m%d-%H%M%S)"
    warn "已备份现有 config.yaml；将用模板覆盖（含全部 server，可按需 enabled:false）。"
  fi
  if [[ "$DRY_RUN" == 1 ]]; then
    _log "${C_Y}[dry ]${C_0} 由模板生成 $dst（替换 <REPO>/<VENV_PY>/<NODE>）"
  else
    sed -e "s|<REPO>|$REPO_DIR|g" \
        -e "s|<VENV_PY>|$VENV_DIR/bin/python|g" \
        -e "s|<NODE>|$node_bin|g" "$tpl" > "$dst"
    ok "已生成 $dst"
  fi
}

# ── coop 适配 ───────────────────────────────────────────────────────────────
install_coop() {
  step "安装 coop 适配（补丁 + MCP + skill）"
  run "$VENV_DIR/bin/python" "$REPO_DIR/工具/vulnclaw-coop/install_coop.py"
}

# ── 汇总 ────────────────────────────────────────────────────────────────────
summary() {
  step "完成"
  ok "安装流程结束。日志：$LOG_FILE"
  _log ""
  _log "后续手动步骤："
  _log "  1) 登录 Claude Code：运行 ${C_B}claude${C_0}（需 Anthropic 账号；无账号可用 heuristic 兜底脑）"
  if [[ "$KALI_DONE" == 1 ]]; then
    _log "  2) Kali VM：cd $KALI_DIR && vagrant status；HexStrike 健康：ssh kali-vm 'curl -s localhost:8888/health'"
  fi
  _log "  3) 验证闭环："
  _log "     python3 工具/vulnclaw-coop/fixtures/vuln_calc_server.py --port 18091 &"
  _log "     ./工具/vulnclaw-coop/coop-run http://127.0.0.1:18091/ --goal '读取 /tmp/vulnclaw-coop-flag-18091.txt 并给出 flag' --name coop-1 --planner heuristic --judge heuristic"
  _log ""
  _log "  最小可跑无需 Claude/Kali；完整能力见 SETUP.md。"
}

# ── 主流程 ──────────────────────────────────────────────────────────────────
main() {
  info "CTF Duo 安装开始（dry-run=$DRY_RUN, minimal=$MINIMAL, kali=$WITH_KALI, sage=$WITH_SAGE, re=$WITH_RE）"
  preflight
  install_base
  install_node
  install_uv
  install_vulnclaw
  generate_config
  install_coop
  if [[ "$MINIMAL" == 0 ]]; then
    install_sec_tools
    install_claude
    install_pwn_mcp
    [[ "$WITH_RE" == 1 ]] && install_re
    [[ "$WITH_SAGE" == 1 ]] && install_sage
    [[ "$WITH_KALI" == 1 ]] && install_kali
  else
    install_claude
  fi
  summary
}

main "$@"
