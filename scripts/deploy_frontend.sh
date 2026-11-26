#!/usr/bin/env bash
# Build the React app and publish it to the stack's S3 site bucket behind CloudFront.
# Usage: scripts/deploy_frontend.sh [stack-name]
set -euo pipefail
STACK="${1:-cloudstream}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"

out() {
  aws cloudformation describe-stacks --stack-name "$STACK" \
    --query "Stacks[0].Outputs[?OutputKey=='$1'].OutputValue" --output text
}

BUCKET="$(out SiteBucketName)"
DIST="$(out DistributionId)"
SITE="$(out SiteUrl)"

python3 "$ROOT/scripts/write_frontend_config.py" --stack "$STACK"
(cd "$ROOT/frontend" && npm ci && npm run build)

# Long cache for hashed assets, no cache for index.html and config.json.
aws s3 sync "$ROOT/frontend/dist" "s3://$BUCKET" --delete \
  --exclude index.html --exclude config.json \
  --cache-control "public,max-age=31536000,immutable"
aws s3 cp "$ROOT/frontend/dist/index.html" "s3://$BUCKET/index.html" --cache-control "no-cache"
aws s3 cp "$ROOT/frontend/dist/config.json" "s3://$BUCKET/config.json" --cache-control "no-cache"
aws cloudfront create-invalidation --distribution-id "$DIST" --paths "/index.html" "/config.json" >/dev/null

echo "Deployed: $SITE"
