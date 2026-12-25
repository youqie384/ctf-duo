#!/usr/bin/env bash
# kali.sh — 本地 Kali 虚拟机统一入口：自动发现 IP、自动开机、执行命令
#
#   ./kali.sh                          交互式 shell
#   ./kali.sh "nmap -sV 10.0.0.5"      执行一条命令
#   ./kali.sh -f local.txt "cmd"       先上传文件到 VM 的 ~/work/ 再执行
#   ./kali.sh --pull /remote/path      从 VM 拉文件到当前目录
#   ./kali.sh --status | --start | --stop | --restart
#
# 虚拟机: libvirt domain "kali"，MAC 52:54:00:e5:9d:2d，用户 kali，key ~/.ssh/id_ed25519_kali
set -uo pipefail

MAC="52:54:00:e5:9d:2d"
BRIDGE="virbr0"
SUBNET="192.168.122"
SSHCFG="$HOME/.ssh/config"
ALIAS="kali-vm"
DOMAIN="kali"
SUDO_FILE="$HOME/.config/kali-vm/sudo.pass"
BOOT_TIMEOUT=120
VSYS_MODE=""

log() { echo "kali.sh: $*" >&2; }
die() { echo "kali.sh: $*" >&2; exit 1; }

# ---------- libvirt 访问方式自动选择 ----------
vsys() {
  case "$VSYS_MODE" in
    direct) virsh -c qemu:///system "$@" ;;
    sg)     sg libvirt -c "virsh -c qemu:///system $(printf '%q ' "$@")" </dev/null ;;
    sudo)   sudo -S -p '' virsh -c qemu:///system "$@" <"$SUDO_FILE" ;;
    *)      return 127 ;;
  esac
}

detect_vsys() {
  virsh -c qemu:///system list >/dev/null 2>&1 && { VSYS_MODE=direct; return 0; }
  sg libvirt -c 'virsh -c qemu:///system list' >/dev/null 2>&1 </dev/null && { VSYS_MODE=sg; return 0; }
  if [ -r "$SUDO_FILE" ] && sudo -S -p '' -v <"$SUDO_FILE" >/dev/null 2>&1; then
    VSYS_MODE=sudo; return 0
  fi
  return 1
}

# ---------- IP 发现 ----------
SWEPT=0
IP_FOUND=""
resolve_ip() {           # 结果写入全局 IP_FOUND（不用子 shell，保证 SWEPT 生效）
  local ip
  IP_FOUND=""
  # 1) libvirt DHCP 租约（最可靠、零延迟）
  if [ -n "$VSYS_MODE" ]; then
    ip=$(vsys domifaddr "$DOMAIN" --source lease 2>/dev/null \
         | awk -v m="$MAC" 'tolower($3)==tolower(m){sub(/\/.*/,"",$4); print $4; exit}')
    [ -n "$ip" ] && { IP_FOUND="$ip"; return 0; }
  fi
  # 2) 宿主 ARP 缓存
  ip=$(ip neigh show dev "$BRIDGE" 2>/dev/null | awk -v m="$MAC" 'tolower($3)==tolower(m){print $1; exit}')
  [ -n "$ip" ] && { IP_FOUND="$ip"; return 0; }

  # 3) 兜底：扫 /24（每个进程只扫一次，开机等 DHCP 时不会反复扫）
  [ "$SWEPT" = 1 ] && return 1
  SWEPT=1
  log "租约和 ARP 都没有，扫描 ${SUBNET}.0/24 ..."
  for i in $(seq 1 254); do ping -c1 -W1 "${SUBNET}.${i}" >/dev/null 2>&1 & done
  wait
  ip=$(ip neigh show dev "$BRIDGE" 2>/dev/null | awk -v m="$MAC" 'tolower($3)==tolower(m){print $1; exit}')
  [ -n "$ip" ] && { IP_FOUND="$ip"; return 0; }
  return 1
}

sync_ssh_config() {
  local ip="$1"
  [ -f "$SSHCFG" ] || return 0
  grep -q "^Host $ALIAS\$" "$SSHCFG" || return 0
  awk -v ip="$ip" -v a="$ALIAS" '
    $1=="Host" { inblk = ($2==a) }
    inblk && $1=="HostName" { print "    HostName " ip; next }
    { print }
  ' "$SSHCFG" > "$SSHCFG.tmp.$$" && mv "$SSHCFG.tmp.$$" "$SSHCFG" && chmod 600 "$SSHCFG"
}

# ---------- 生命周期 ----------
domain_state() { vsys domstate "$DOMAIN" 2>/dev/null | tr -d ' \n'; }

start_vm() {
  local st; st=$(domain_state)
  case "$st" in
    running) return 0 ;;
    paused)  log "域处于 paused，resume"; vsys resume "$DOMAIN" ;;
    "")      die "找不到 libvirt 域 $DOMAIN（或无权访问）。检查 'virsh -c qemu:///system list --all'。" ;;
    *)       log "域状态 $st，启动中..."; vsys start "$DOMAIN" ;;
  esac
}

# 客人自查：优先从 guest 内部 poweroff（干净、不依赖 ACPI）
poweroff_guest() {
  local i
  ssh -o BatchMode=yes -o ConnectTimeout=5 "$ALIAS" \
      "echo kali | sudo -S -p '' systemctl poweroff" >/dev/null 2>&1
  for i in $(seq 1 45); do
    [ "$(domain_state)" != "running" ] && return 0
    sleep 1
  done
  # 退回 ACPI
  vsys shutdown "$DOMAIN" >/dev/null 2>&1
  for i in $(seq 1 20); do
    [ "$(domain_state)" != "running" ] && return 0
    sleep 1
  done
  return 1
}

wait_ssh() {
  local i
  for i in $(seq 1 "$BOOT_TIMEOUT"); do
    resolve_ip
    if [ -n "$IP_FOUND" ] && ssh -o BatchMode=yes -o ConnectTimeout=3 "$ALIAS" true 2>/dev/null; then
      echo "$IP_FOUND"; return 0
    fi
    sleep 1
  done
  return 1
}

ensure_up() {
  detect_vsys || die "无法访问 libvirt（不在 libvirt 组、也没有 sudo 凭据）。"
  local st; st=$(domain_state)
  [ "$st" = "running" ] || start_vm
  local ip; ip=$(wait_ssh) || die "等了 ${BOOT_TIMEOUT}s 仍连不上 VM。可用 --status 查看，或看 VNC 127.0.0.1:5900。"
  sync_ssh_config "$ip"
  echo "$ip"
}

usage() { sed -n '2,13p' "$0" | sed 's/^# \{0,1\}//'; }

ACTION="run"; PULL=""; PUSH=()
while [ $# -gt 0 ]; do
  case "$1" in
    -f) PUSH+=("$2"); shift 2 ;;
    --pull) PULL="$2"; shift 2 ;;
    --status|--start|--stop|--restart) ACTION="${1#--}"; shift ;;
    -h|--help) usage; exit 0 ;;
    *) break ;;
  esac
done

case "$ACTION" in
  status)
    detect_vsys || die "无法访问 libvirt。"
    echo "访问方式: $VSYS_MODE"
    vsys list --all
    st=$(domain_state); echo "域 $DOMAIN: ${st:-未知}"
    resolve_ip; echo "IP(MAC 匹配): ${IP_FOUND:-未知}"
    ip="$IP_FOUND"
    [ -n "$ip" ] && ssh -o BatchMode=yes -o ConnectTimeout=4 "$ALIAS" 'uptime -p' 2>/dev/null && echo "SSH: 可达" || true
    exit 0 ;;
  stop)
    detect_vsys || die "无法访问 libvirt。"
    if poweroff_guest; then echo "已关机"; exit 0; fi
    log "关机超时，强制关闭"; vsys destroy "$DOMAIN" >/dev/null 2>&1; echo "已强制关闭"; exit 0 ;;
  start)
    detect_vsys || die "无法访问 libvirt。"
    start_vm; ip=$(wait_ssh) && { sync_ssh_config "$ip"; echo "已启动: $ip"; } || die "启动后连不上"
    exit 0 ;;
  restart)
    detect_vsys || die "无法访问 libvirt。"
    poweroff_guest || vsys destroy "$DOMAIN" >/dev/null 2>&1
    for _ in $(seq 1 15); do [ "$(domain_state)" = "running" ] || break; sleep 1; done
    start_vm; ip=$(wait_ssh) && { sync_ssh_config "$ip"; echo "已重启: $ip"; } || die "重启后连不上"
    exit 0 ;;
esac

IP=$(ensure_up)
log "VM $IP"

if [ -n "$PULL" ]; then
  scp -q "$ALIAS:$PULL" . || die "拉取失败: $PULL"
  echo "已拉取到 $(basename "$PULL")"
  exit 0
fi

for f in "${PUSH[@]:-}"; do
  [ -n "$f" ] || continue
  [ -e "$f" ] || die "本地文件不存在: $f"
  ssh "$ALIAS" 'mkdir -p ~/work'
  scp -q "$f" "$ALIAS:~/work/" || die "上传失败: $f"
  log "已上传 $(basename "$f") -> ~/work/"
done

if [ $# -eq 0 ]; then exec ssh -t "$ALIAS"; fi
exec ssh "$ALIAS" "$*"
