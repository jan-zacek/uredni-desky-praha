#!/usr/bin/env bash
set -Eeuo pipefail

if [[ "${EUID}" -ne 0 ]]; then
  echo "Run as root: sudo bash deploy/hetzner/install.sh" >&2
  exit 1
fi

SOURCE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
TARGET_DIR="${EDESK_HOME:-/opt/uredni-desky}"
USER_HOME="${EDESK_USER_HOME:-/var/lib/edesk}"
ENV_DIR="/etc/edesk"
ENV_FILE="${ENV_DIR}/edesk.env"
LOG_DIR="/var/log/edesk"
COLLECTOR_DIR="${EDESK_COLLECTOR_DIR:-$TARGET_DIR/collector/runs}"

apt-get update
apt-get install -y ca-certificates cron git openssh-client python3 python3-pip python3-venv rsync
timedatectl set-timezone Europe/Prague

if ! id edesk >/dev/null 2>&1; then
  useradd --system --create-home --home-dir "$USER_HOME" --shell /usr/sbin/nologin edesk
fi

mkdir -p "$TARGET_DIR" "$ENV_DIR" "$LOG_DIR" "$COLLECTOR_DIR" "$USER_HOME/.ssh"
chmod 700 "$USER_HOME/.ssh"

if [[ "$SOURCE_DIR" != "$TARGET_DIR" ]]; then
  rsync -a --delete \
    --exclude .git \
    --exclude .venv \
    --exclude __pycache__ \
    --exclude collector \
    --exclude data/runs \
    --exclude data/deltas \
    --exclude data/state \
    --exclude edesk.sqlite \
    --exclude site \
    --exclude logs \
    --exclude attachments \
    "$SOURCE_DIR"/ "$TARGET_DIR"/
fi

chown -R edesk:edesk "$TARGET_DIR" "$LOG_DIR" "$COLLECTOR_DIR" "$USER_HOME"
chmod +x "$TARGET_DIR/deploy/hetzner/edesk-job.sh"

if [[ ! -f "$ENV_FILE" ]]; then
  install -m 0640 -o root -g edesk "$TARGET_DIR/deploy/hetzner/edesk.env.example" "$ENV_FILE"
  echo "Created $ENV_FILE."
else
  echo "Keeping existing $ENV_FILE."
fi

if [[ ! -f "$USER_HOME/.ssh/config" ]]; then
  cat >"$USER_HOME/.ssh/config" <<EOF
Host github.com
  HostName github.com
  User git
  IdentityFile $USER_HOME/.ssh/id_ed25519
  IdentitiesOnly yes
EOF
  chown edesk:edesk "$USER_HOME/.ssh/config"
  chmod 600 "$USER_HOME/.ssh/config"
fi

if [[ ! -d "$TARGET_DIR/.venv" ]]; then
  runuser -u edesk -- python3 -m venv "$TARGET_DIR/.venv"
fi

runuser -u edesk -- "$TARGET_DIR/.venv/bin/python" -m pip install --upgrade pip
runuser -u edesk -- "$TARGET_DIR/.venv/bin/python" -m pip install -e "$TARGET_DIR[dev]"

install -m 0644 -o root -g root "$TARGET_DIR/deploy/hetzner/edesk.cron" /etc/cron.d/edesk
systemctl restart cron

echo "Installed Uredni desky collector runner."
echo "Next:"
echo "  1) Ensure $USER_HOME/.ssh/id_ed25519 exists for user edesk."
echo "  2) Add $USER_HOME/.ssh/id_ed25519.pub as a read-only GitHub deploy key."
echo "  3) Test: sudo -u edesk $TARGET_DIR/deploy/hetzner/edesk-job.sh"
echo "  4) Run local sync from Windows: .\\scripts\\sync.ps1"
