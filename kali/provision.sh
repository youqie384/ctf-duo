#!/usr/bin/env bash
# ============================================================================
# CTF Duo — Kali VM 内 provision（由 Vagrant 以 root 执行）
# 安装 HexStrike AI（server + MCP 桥）与常用渗透工具，并设 systemd 自启。
# ============================================================================
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive

echo "[provision] apt 基础工具"
apt-get update -y
apt-get install -y python3 python3-venv python3-pip git curl wget jq unzip \
  nmap ffuf sqlmap dirb hydra john binwalk foremost steghide exiftool \
  tshark tcpdump socat netcat-openbsd ltrace gobuster nikto whatweb

HS_DIR=/opt/hexstrike-ai
if [[ ! -d "$HS_DIR/.git" ]]; then
  echo "[provision] 克隆 HexStrike"
  git clone https://github.com/0x4m4/hexstrike-ai.git "$HS_DIR"
fi

echo "[provision] HexStrike venv + 依赖"
python3 -m venv "$HS_DIR/.venv"
"$HS_DIR/.venv/bin/pip" install --upgrade pip
"$HS_DIR/.venv/bin/pip" install -r "$HS_DIR/requirements.txt"

echo "[provision] 命令包装器"
cat > /usr/local/bin/hexstrike_server <<EOF
#!/bin/sh
exec "$HS_DIR/.venv/bin/python" "$HS_DIR/hexstrike_server.py" "\$@"
EOF
cat > /usr/local/bin/hexstrike_mcp <<EOF
#!/bin/sh
exec "$HS_DIR/.venv/bin/python" "$HS_DIR/hexstrike_mcp.py" "\$@"
EOF
chmod +x /usr/local/bin/hexstrike_server /usr/local/bin/hexstrike_mcp

echo "[provision] systemd 服务（:8888 自启）"
cat > /etc/systemd/system/hexstrike.service <<EOF
[Unit]
Description=HexStrike AI MCP Server
After=network.target

[Service]
Type=simple
ExecStart=/usr/local/bin/hexstrike_server --port 8888
Restart=on-failure
RestartSec=3
WorkingDirectory=$HS_DIR

[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl enable --now hexstrike.service

echo "[provision] 健康检查"
sleep 3
curl -fsS http://127.0.0.1:8888/health >/dev/null 2>&1 \
  && echo "[provision] HexStrike 健康 OK" \
  || echo "[provision] 警告：HexStrike 暂未响应，稍后用 'systemctl status hexstrike' 排查"

echo "[provision] 完成"
