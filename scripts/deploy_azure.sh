#!/usr/bin/env bash
# Deploy CloudStream to Azure with one command: infrastructure, backend, website, smoke test.
#
#   az login                       # once, with the account that has the (student) subscription
#   scripts/deploy_azure.sh --teacher-email you@example.com
#
# Flags:
#   --teacher-email EMAIL   required; this email becomes a teacher when it signs up (comma-separate several)
#   --teacher-password PW   used by the smoke test; asked for if omitted
#   --name NAME             resource name prefix (default cloudstream)
#   --location REGION       default centralindia (try southindia, eastasia, uksouth ... if a quota error appears)
#   --resource-group RG     default <name>-rg
#   --ai off|gemini         default off;  --gemini-key KEY
#   --telegram-token T --telegram-username U     optional bot
#   --no-cosmos-free        use if this subscription already has a free-tier Cosmos DB account
#   --no-smoke              skip the end-to-end test
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
NAME=cloudstream LOCATION=centralindia RG="" AI=off GEMINI_KEY="" TG_TOKEN="" TG_USER=""
TEACHERS="" TEACHER_PW="" COSMOS_FREE=true SMOKE=1

while [[ $# -gt 0 ]]; do
  case "$1" in
    --teacher-email) TEACHERS="$2"; shift 2 ;;
    --teacher-password) TEACHER_PW="$2"; shift 2 ;;
    --name) NAME="$2"; shift 2 ;;
    --location) LOCATION="$2"; shift 2 ;;
    --resource-group) RG="$2"; shift 2 ;;
    --ai) AI="$2"; shift 2 ;;
    --gemini-key) GEMINI_KEY="$2"; shift 2 ;;
    --telegram-token) TG_TOKEN="$2"; shift 2 ;;
    --telegram-username) TG_USER="$2"; shift 2 ;;
    --no-cosmos-free) COSMOS_FREE=false; shift ;;
    --no-smoke) SMOKE=0; shift ;;
    -h|--help) sed -n 2,20p "$0"; exit 0 ;;
    *) echo "Unknown flag: $1" >&2; exit 2 ;;
  esac
done
RG="${RG:-$NAME-rg}"
[[ -n "$TEACHERS" ]] || { echo "Give --teacher-email you@example.com (that account becomes the teacher)." >&2; exit 2; }
FIRST_TEACHER="${TEACHERS%%,*}"

step() { printf '\n\033[1m==> %s\033[0m\n' "$*"; }
need() { command -v "$1" >/dev/null || { echo "Missing '$1'. $2" >&2; exit 1; }; }

need az "Install the Azure CLI: brew install azure-cli"
need python3 "Install Python 3."
need npm "Install Node.js 20+."

step "Checking your Azure login"
az account show >/dev/null 2>&1 || { echo "Run 'az login' first." >&2; exit 1; }
SUB_NAME="$(az account show --query name -o tsv)"
echo "Subscription: $SUB_NAME"

STATE_DIR="$ROOT/.deploy"; mkdir -p "$STATE_DIR"
STATE="$STATE_DIR/azure-$NAME.env"
# shellcheck disable=SC1090
[[ -f "$STATE" ]] && source "$STATE"
if [[ -z "${JWT_SECRET:-}" ]]; then
  JWT_SECRET="$(python3 -c 'import secrets; print(secrets.token_urlsafe(48))')"
  TG_SECRET="$(python3 -c 'import secrets; print(secrets.token_hex(24))')"
  printf 'JWT_SECRET=%q\nTG_SECRET=%q\n' "$JWT_SECRET" "$TG_SECRET" > "$STATE"
  chmod 600 "$STATE"
fi

step "Registering resource providers (first time only, can take a few minutes)"
for ns in Microsoft.Web Microsoft.Storage Microsoft.DocumentDB Microsoft.Communication Microsoft.EventGrid \
          Microsoft.Insights Microsoft.OperationalInsights; do
  az provider register --namespace "$ns" --wait >/dev/null
  echo "  $ns"
done

step "Creating resource group $RG in $LOCATION"
az group create --name "$RG" --location "$LOCATION" >/dev/null

step "Deploying infrastructure (Cosmos DB, Storage, Functions, Event Grid, email)"
OUT="$(az deployment group create --resource-group "$RG" --template-file "$ROOT/infra/azure/main.bicep" \
  --parameters name="$NAME" location="$LOCATION" jwtSecret="$JWT_SECRET" teacherEmails="$TEACHERS" \
               aiProvider="$AI" geminiApiKey="$GEMINI_KEY" telegramBotToken="$TG_TOKEN" \
               telegramWebhookSecret="${TG_SECRET:-}" telegramBotUsername="$TG_USER" cosmosFreeTier="$COSMOS_FREE" \
  --query properties.outputs -o json)" || {
  echo
  echo "Infrastructure deployment failed. Common fixes:" >&2
  echo "  * 'free tier' error      -> add --no-cosmos-free (only one free Cosmos DB account per subscription)" >&2
  echo "  * quota / region error   -> try --location southindia (or eastasia, uksouth, westeurope)" >&2
  echo "  * provider not registered-> wait a minute and re-run" >&2
  exit 1
}
get() { python3 -c "import json,sys; print(json.loads(sys.argv[1])['$1']['value'])" "$OUT"; }
APP="$(get functionAppName)"; API="$(get apiUrl)"; SITE="$(get siteUrl)"; STORAGE="$(get storageAccountName)"
echo "  API:  $API"; echo "  Site: $SITE"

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
az storage blob service-properties update --account-name "$STORAGE" --account-key "$KEY" --static-website \
  --index-document index.html --404-document index.html >/dev/null
python3 - "$API" <<'PY'
import json, sys
from pathlib import Path
cfg = {"mock": False, "provider": "azure", "apiUrl": sys.argv[1]}
Path("frontend/public/config.json").write_text(json.dumps(cfg, indent=2) + "\n")
PY
(cd "$ROOT/frontend" && npm ci --silent && npm run build --silent)
az storage blob upload-batch --account-name "$STORAGE" --account-key "$KEY" --destination '$web' \
  --source "$ROOT/frontend/dist" --overwrite >/dev/null
echo "  $SITE"

if [[ -n "$TG_TOKEN" ]]; then
  step "Pointing the Telegram bot at the new API"
  TG_REPLY="$(curl -s -m 30 "https://api.telegram.org/bot$TG_TOKEN/setWebhook" --data-urlencode "url=$API/telegram/webhook" \
    --data-urlencode "secret_token=${TG_SECRET:-}" || true)"
  if echo "$TG_REPLY" | grep -q '"ok":true'; then
    echo "  webhook set: Telegram will now send messages to $API/telegram/webhook"
  else
    echo "  WARNING: Telegram refused the webhook. Its answer: $TG_REPLY" >&2
    echo "  (check the token and username; a revoked or mistyped token is the usual cause)" >&2
  fi
fi

if [[ "$SMOKE" == 1 ]]; then
  step "Smoke test (a real submission, end to end)"
  if [[ -z "$TEACHER_PW" ]]; then read -r -s -p "Choose a password for $FIRST_TEACHER (8+ chars): " TEACHER_PW; echo; fi
  python3 "$ROOT/scripts/smoke_azure.py" --api "$API" --site "$SITE" \
    --teacher-email "$FIRST_TEACHER" --teacher-password "$TEACHER_PW" || echo "Smoke test reported problems (see above)."
fi

printf '\nAPI_URL=%q\nSITE_URL=%q\nFUNCTION_APP=%q\nRESOURCE_GROUP=%q\nSTORAGE=%q\n' "$API" "$SITE" "$APP" "$RG" "$STORAGE" >> "$STATE"
cat <<DONE

Done.
  Open the site:  $SITE
  Sign up with $FIRST_TEACHER to get the teacher account; everyone else becomes a student.
  Logs:           az functionapp log tail --resource-group $RG --name $APP
  Tear it all down:  az group delete --name $RG --yes
DONE
