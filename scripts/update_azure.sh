#!/usr/bin/env bash
# Push new code to an Azure deployment that already exists: backend + website only.
# It does NOT touch the infrastructure or any app setting (Telegram token, Gemini key, ...).
#
#   scripts/update_azure.sh                  # resource group cloudstream-rg
#   scripts/update_azure.sh --resource-group my-rg
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
RG="cloudstream-rg"
while [[ $# -gt 0 ]]; do
  case "$1" in
    --resource-group) RG="$2"; shift 2 ;;
    -h|--help) sed -n 2,7p "$0"; exit 0 ;;
    *) echo "Unknown flag: $1" >&2; exit 2 ;;
  esac
done

step() { printf '\n\033[1m==> %s\033[0m\n' "$*"; }
command -v az >/dev/null || { echo "Install the Azure CLI first." >&2; exit 1; }
command -v npm >/dev/null || { echo "Install Node.js 20+ first." >&2; exit 1; }
az account show >/dev/null 2>&1 || { echo "Run 'az login' first." >&2; exit 1; }

step "Reading the names of your deployed resources"
OUT="$(az deployment group show --resource-group "$RG" --name main --query properties.outputs -o json)"
get() { python3 -c "import json,sys; print(json.loads(sys.argv[1])['$1']['value'])" "$OUT"; }
APP="$(get functionAppName)"; API="$(get apiUrl)"; SITE="$(get siteUrl)"; STORAGE="$(get storageAccountName)"
echo "  App: $APP"; echo "  API: $API"

step "Packaging and publishing the backend"
python3 "$ROOT/scripts/build_azure_package.py"
az functionapp deployment source config-zip --resource-group "$RG" --name "$APP" \
  --src "$ROOT/build/azure_app.zip" --build-remote true --timeout 600 >/dev/null
echo "  Waiting for the Functions host to start ..."
for _ in $(seq 1 30); do
  code="$(curl -s -o /dev/null -w '%{http_code}' "$API/verify/CS-0000-0000" || true)"
  [[ "$code" == "404" || "$code" == "400" ]] && break
  sleep 5
done

step "Publishing the website"
KEY="$(az storage account keys list --resource-group "$RG" --account-name "$STORAGE" --query '[0].value' -o tsv)"
python3 - "$API" "$ROOT" <<'PY'
import json, sys
from pathlib import Path
cfg = {"mock": False, "provider": "azure", "apiUrl": sys.argv[1]}
Path(sys.argv[2], "frontend/public/config.json").write_text(json.dumps(cfg, indent=2) + "\n")
PY
(cd "$ROOT/frontend" && npm ci --silent && npm run build --silent)
az storage blob upload-batch --account-name "$STORAGE" --account-key "$KEY" --destination '$web' \
  --source "$ROOT/frontend/dist" --overwrite >/dev/null

printf '\n\033[1mDone.\033[0m Open %s and hard-refresh the page (Cmd+Shift+R).\n' "$SITE"
