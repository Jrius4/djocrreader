#!/usr/bin/env bash
#
# Rotate the GLM-OCR bearer token end to end.
#
# Rotation is a LAST RESORT: Modal secret values cannot be read back, so this
# throws away a credential you can never recover. Before running it, work
# through the glm-ocr-ops skill -- the usual cause of a 401 is a caller holding
# a stale copy of a perfectly good key (Docker reads env_file only at container
# creation), not a wrong secret.
#
# This script exists because the procedure has four steps that must all happen,
# and half-executing it is exactly how the endpoint ends up refusing a key that
# looks correct in every file you can read.
#
#   1. write the new value into the Modal secret
#   2. write the SAME value into every .env that consumes it
#   3. bump DEPLOY_REVISION so `modal deploy` counts as new code -- Modal only
#      invalidates a memory snapshot on new code/config, and the snapshot is
#      what actually holds the key vLLM enforces
#   4. redeploy, then recreate any consumer that caches its environment
#
# The key is never echoed, never passed on a command line that gets logged, and
# never written to the shell history file of a non-interactive shell.
#
# Usage:  ./rotate_key.sh [--dry-run]

set -euo pipefail

cd "$(dirname "$0")"

DRY_RUN=0
[[ "${1:-}" == "--dry-run" ]] && DRY_RUN=1

REPO_ROOT="$(cd ../.. && pwd)"
BACKEND_ENV="$REPO_ROOT/backend/.env"
INFRA_ENV="./.env"
SNAPSHOT="./glm_ocr_snapshot.py"

say() { printf '\n\033[1m%s\033[0m\n' "$*"; }
run() { if (( DRY_RUN )); then printf '  [dry-run] %s\n' "$*"; else eval "$@"; fi; }

for f in "$BACKEND_ENV" "$SNAPSHOT"; do
  [[ -f "$f" ]] || { echo "missing required file: $f" >&2; exit 1; }
done
command -v openssl >/dev/null || { echo "openssl is required" >&2; exit 1; }

# 24 bytes hex = 48 chars, matching what the README documents and what the
# current deployment uses.
NEW_KEY="$(openssl rand -hex 24)"
FINGERPRINT="$(printf '%s' "$NEW_KEY" | shasum -a 256 | cut -c1-12)"

say "New key generated: len=${#NEW_KEY} sha256=${FINGERPRINT}"
echo "  (the value itself is never printed; compare this fingerprint after each step)"

say "1/4  Modal secret \`unlimited-ocr-auth\`"
if (( DRY_RUN )); then
  echo "  [dry-run] uv run modal secret create unlimited-ocr-auth API_KEY=<new> --force"
else
  uv run modal secret create unlimited-ocr-auth API_KEY="$NEW_KEY" --force
fi

# set_key FILE -- rewrite GLM_OCR_API_KEY in place, appending it if absent.
# Done with python rather than sed so the value is passed via the environment
# and never appears in an argv that ps or a log could capture.
set_key() {
  local file="$1"
  if (( DRY_RUN )); then
    printf '  [dry-run] set GLM_OCR_API_KEY in %s\n' "$file"
    return
  fi
  NEW_KEY="$NEW_KEY" TARGET="$file" python3 - <<'PY'
import os, pathlib
key = os.environ["NEW_KEY"]
path = pathlib.Path(os.environ["TARGET"])
lines = path.read_text().splitlines(keepends=True) if path.exists() else []
out, replaced = [], False
for line in lines:
    if line.startswith("GLM_OCR_API_KEY="):
        out.append("GLM_OCR_API_KEY=%s\n" % key)
        replaced = True
    else:
        out.append(line)
if not replaced:
    if out and not out[-1].endswith("\n"):
        out.append("\n")
    out.append("GLM_OCR_API_KEY=%s\n" % key)
path.write_text("".join(out))
print("  %s GLM_OCR_API_KEY in %s" % ("updated" if replaced else "appended", path))
PY
}

say "2/4  Local env files"
set_key "$BACKEND_ENV"
set_key "$INFRA_ENV"
echo "  NOTE: any other repo consuming this endpoint needs the same value."
echo "        Its own .env is not managed here -- see the glm-ocr-ops skill."

say "3/4  DEPLOY_REVISION in $SNAPSHOT"
if (( DRY_RUN )); then
  echo "  [dry-run] bump DEPLOY_REVISION"
else
  REVISION="$(date +%Y-%m-%d)-key-rotation" python3 - <<'PY'
import os, pathlib, re
path = pathlib.Path("glm_ocr_snapshot.py")
src = path.read_text()
new = os.environ["REVISION"]
pattern = re.compile(r'^DEPLOY_REVISION = ".*"$', re.M)
if not pattern.search(src):
    raise SystemExit(
        "DEPLOY_REVISION not found in glm_ocr_snapshot.py. Without it the "
        "deploy may reuse the snapshot holding the old key -- add it before "
        "rotating. See the glm-ocr-ops skill."
    )
# Keep revisions unique even for two rotations on the same day, or Modal sees
# identical code and the snapshot survives.
existing = pattern.search(src).group(0)
if new in existing:
    new = new + "-b"
path.write_text(pattern.sub('DEPLOY_REVISION = "%s"' % new, src, count=1))
print("  DEPLOY_REVISION -> %s" % new)
PY
fi

say "4/4  Deploy, then refresh consumers"
if (( DRY_RUN )); then
  echo "  [dry-run] uv run modal deploy glm_ocr_snapshot.py"
  echo "  [dry-run] docker compose up -d --force-recreate backend"
else
  uv run modal deploy glm_ocr_snapshot.py
  # Docker reads env_file once, at container creation. Skipping this leaves the
  # backend authenticating with the key you just replaced.
  if command -v docker >/dev/null && [[ -f "$REPO_ROOT/docker-compose.yml" ]]; then
    ( cd "$REPO_ROOT" && docker compose up -d --force-recreate backend )
  else
    echo "  docker compose not run here; recreate consumers yourself."
  fi
fi

say "Done. Verify:"
cat <<EOF
  # the container must report the fingerprint printed above
  docker compose exec -T backend python -c "
import hashlib, os; k=os.environ['GLM_OCR_API_KEY']
print('len=%d sha256=%s' % (len(k), hashlib.sha256(k.encode()).hexdigest()[:12]))"
      expected: len=${#NEW_KEY} sha256=${FINGERPRINT}

  # the endpoint must accept it (a fresh deploy re-captures the snapshot first,
  # so allow several minutes, and longer if A10G capacity is tight)
  curl -sS -X POST http://127.0.0.1:8034/api/vision/readers/glm/wake/
      expected: {"woke":true,"key_rejected":false}

  docker compose exec -T backend python manage.py verify_ocr_stack --live-glm --wake-timeout 300
EOF
