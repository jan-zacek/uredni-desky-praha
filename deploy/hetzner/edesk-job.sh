#!/usr/bin/env bash
set -euo pipefail

ENV_FILE="${EDESK_ENV_FILE:-/etc/edesk/edesk.env}"

if [ -f "$ENV_FILE" ]; then
  set -a
  source "$ENV_FILE"
  set +a
fi

REPO="${EDESK_HOME:-/opt/uredni-desky}"
EDESK_USER_HOME="${EDESK_USER_HOME:-/var/lib/edesk}"
LOCK_FILE="${EDESK_LOCK_FILE:-/tmp/edesk.lock}"
LOCK_WAIT="${EDESK_LOCK_WAIT_SECONDS:-1800}"
BRANCH="${EDESK_BRANCH:-main}"
REMOTE="${EDESK_REMOTE:-origin}"
PYTHON="$REPO/.venv/bin/python"
COLLECTOR_DIR="${EDESK_COLLECTOR_DIR:-$REPO/collector/runs}"

export HOME="$EDESK_USER_HOME"
if [ -z "${GIT_SSH_COMMAND:-}" ] && [ -f "$HOME/.ssh/id_ed25519" ]; then
  export GIT_SSH_COMMAND="ssh -i $HOME/.ssh/id_ed25519 -o IdentitiesOnly=yes -o UserKnownHostsFile=$HOME/.ssh/known_hosts"
fi

exec 9>"$LOCK_FILE"
flock -w "$LOCK_WAIT" 9

cd "$REPO"

if [ ! -x "$PYTHON" ]; then
  echo "Missing Python runtime: $PYTHON" >&2
  exit 65
fi

mkdir -p "$COLLECTOR_DIR" logs

git fetch "$REMOTE" "$BRANCH"
git reset --hard "$REMOTE/$BRANCH"

RUN_ID="$(date -u +%Y%m%dT%H%M%SZ)"

"$PYTHON" -m edesk.collect \
  --config config/sources.yaml \
  --output "${COLLECTOR_DIR}/${RUN_ID}.jsonl" \
  --run-log "${COLLECTOR_DIR}/${RUN_ID}.json" \
  --run-id "$RUN_ID"

find "$COLLECTOR_DIR" -type f -name '20*.json' -mtime +30 -delete
find "$COLLECTOR_DIR" -type f -name '20*.jsonl' -mtime +30 -delete

if [ -n "$(git status --short --untracked-files=no)" ]; then
  echo "Tracked changes remain after edesk job; runtime data should be ignored." >&2
  git status --short --untracked-files=no >&2
  exit 70
fi

echo "Edesk collector finished: ${RUN_ID}"
