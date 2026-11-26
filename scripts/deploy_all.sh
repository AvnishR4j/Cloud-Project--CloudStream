#!/usr/bin/env bash
# One command from an empty AWS account to a working CloudStream with demo data, checked end to end.
#
#   scripts/deploy_all.sh --email you@example.com --name "Ishani Rana" --password 'Teach3rPass1'
#
# Options:
#   --stack NAME            stack name (default cloudstream)
#   --region REGION         default ap-south-1
#   --ai bedrock|gemini|off|auto   default auto (picks what the account can use)
#   --sender-email ADDR     SES-verified address for email receipts (optional)
#   --telegram-token TOKEN  bot token from @BotFather (optional)
#   --students N            demo students to seed (default 24)
#   --reseed                seed a fresh demo class even if this stack was seeded before
#   --no-seed / --no-smoke  skip those steps
#
# Safe to re-run: deploys are incremental, the teacher is updated in place, and seeding happens once.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

STACK=cloudstream REGION=ap-south-1 AI=auto SENDER="" TG="" STUDENTS=24
EMAIL="" NAME="" PASSWORD="" SEED=1 RESEED=0 SMOKE=1
while [[ $# -gt 0 ]]; do
  case "$1" in
    --stack) STACK="$2"; shift 2 ;;
    --region) REGION="$2"; shift 2 ;;
    --ai) AI="$2"; shift 2 ;;
    --sender-email) SENDER="$2"; shift 2 ;;
    --telegram-token) TG="$2"; shift 2 ;;
    --students) STUDENTS="$2"; shift 2 ;;
    --email) EMAIL="$2"; shift 2 ;;
    --name) NAME="$2"; shift 2 ;;
    --password) PASSWORD="$2"; shift 2 ;;
    --reseed) RESEED=1; shift ;;
    --no-seed) SEED=0; shift ;;
    --no-smoke) SMOKE=0; shift ;;
    -h|--help) sed -n '2,17p' "$0"; exit 0 ;;
    *) echo "Unknown option $1"; exit 2 ;;
  esac
done
[[ -n "$EMAIL" && -n "$NAME" && -n "$PASSWORD" ]] || { echo "Need --email, --name and --password for the teacher account."; exit 2; }

export AWS_REGION="$REGION" AWS_DEFAULT_REGION="$REGION"
STATE_DIR="$ROOT/.deploy"; mkdir -p "$STATE_DIR"
STATE="$STATE_DIR/$STACK.env"
step() { printf '\n\033[1;34m==> %s\033[0m\n' "$*"; }

step "Checking tools"
for tool in aws sam python3 node npm; do
  command -v "$tool" >/dev/null || { echo "Missing '$tool'. See README > Deploy to AWS > Prerequisites."; exit 1; }
done
python3 -c "import boto3" 2>/dev/null || pip install -q boto3 reportlab
python3 -c "import reportlab" 2>/dev/null || pip install -q reportlab

step "Preflight: can this account run CloudStream?"
PRE_OUT="$(python3 scripts/preflight.py --region "$REGION" | tee /dev/stderr)" || { echo "Fix the problems above, then re-run."; exit 1; }
if [[ "$AI" == auto ]]; then
  AI="$(grep -o 'AI_PROVIDER=[a-z]*' <<<"$PRE_OUT" | tail -1 | cut -d= -f2)"
fi
echo "AI provider: $AI"

step "Building the backend (sam build)"
sam build

step "Deploying the stack '$STACK' (first time takes about 5 minutes)"
OVERRIDES=("AiProvider=$AI")
[[ -n "$SENDER" ]] && OVERRIDES+=("SenderEmail=$SENDER")
[[ -f "$STATE" ]] && source "$STATE"
[[ -n "${TELEGRAM_BOT:-}" ]] && OVERRIDES+=("TelegramBotUsername=$TELEGRAM_BOT")
sam deploy --stack-name "$STACK" --region "$REGION" --no-confirm-changeset --no-fail-on-empty-changeset \
  --capabilities CAPABILITY_IAM --resolve-s3 --parameter-overrides "${OVERRIDES[@]}"

step "Teacher account"
python3 scripts/create_teacher.py --stack "$STACK" --email "$EMAIL" --name "$NAME" --password "$PASSWORD"

step "Website (build, upload to S3, invalidate CloudFront)"
scripts/deploy_frontend.sh "$STACK"

if [[ -n "$TG" ]]; then
  step "Telegram bot"
  TG_OUT="$(python3 scripts/setup_telegram.py --stack "$STACK" --token "$TG" | tee /dev/stderr)"
  BOT="$(grep -oE 'TelegramBotUsername=[A-Za-z0-9_]+' <<<"$TG_OUT" | head -1 | cut -d= -f2)"
  if [[ -n "$BOT" && "$BOT" != "${TELEGRAM_BOT:-}" ]]; then
    echo "TELEGRAM_BOT=$BOT" >> "$STATE"
    sam deploy --stack-name "$STACK" --region "$REGION" --no-confirm-changeset --no-fail-on-empty-changeset \
      --capabilities CAPABILITY_IAM --resolve-s3 --parameter-overrides "${OVERRIDES[@]}" "TelegramBotUsername=$BOT"
  fi
fi

if [[ "$SEED" == 1 ]] && { [[ "$RESEED" == 1 ]] || ! grep -q '^SEEDED=1' "$STATE" 2>/dev/null; }; then
  step "Demo class: $STUDENTS students, uploads go through the real pipeline"
  python3 scripts/seed_demo.py --stack "$STACK" --teacher-email "$EMAIL" --students "$STUDENTS" | tee "$STATE_DIR/$STACK-seed.log"
  echo "SEEDED=1" >> "$STATE"
  echo "Waiting 60 s for the pipeline to finish the seeded uploads..."
  sleep 60
fi

if [[ "$SMOKE" == 1 ]]; then
  step "End-to-end smoke test"
  python3 scripts/smoke_test.py --stack "$STACK" || echo "Smoke test reported failures: see above."
fi

SITE="$(aws cloudformation describe-stacks --stack-name "$STACK" --query "Stacks[0].Outputs[?OutputKey=='SiteUrl'].OutputValue" --output text)"
DASH="$(aws cloudformation describe-stacks --stack-name "$STACK" --query "Stacks[0].Outputs[?OutputKey=='DashboardUrl'].OutputValue" --output text)"
step "Done"
echo "  Website:    $SITE"
echo "  Teacher:    $EMAIL"
echo "  Dashboard:  $DASH"
[[ -f "$STATE_DIR/$STACK-seed.log" ]] && grep -E "^Class |First student" "$STATE_DIR/$STACK-seed.log" | sed 's/^/  /'
echo "  Next: python3 scripts/tune_thresholds.py --stack $STACK   (after the seeded class has finished processing)"
