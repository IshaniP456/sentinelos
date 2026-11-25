#!/usr/bin/env bash
# Shut down the SentinelOS hackathon deployment (AWS account 737876441172, us-east-1).
#
# The judged demo ran a demo-grade API authorizer that treated every caller as
# an administrator. That code is gone from the repository, but a deployment made
# before the change still runs it until it is locked or deleted.
#
# Modes. Nothing happens without one, and nothing is deleted without typing
# the account number:
#
#   ./scripts/teardown.sh status   read-only: what still exists
#   ./scripts/teardown.sh lock     make the old public API refuse every call (seconds; a redeploy undoes it)
#   ./scripts/teardown.sh delete   delete the three stacks, the retained tables and the Amplify app
#
# Run it where the team's AWS credentials work (the workshop VS Code terminal).
set -euo pipefail

ACCOUNT="737876441172"
REGION="us-east-1"
API_STACK="sentinelos-api"
WORKFLOW_STACK="sentinel-workflow-tishneet"
DATA_STACK="sentinel-data"
AMPLIFY_APP="d1awkbyla46117"
OLD_AUTHORIZER_FN="sentinelos-api-AuthorizerFunction-zDNAXNlw4mf4"
# DeletionPolicy: Retain in backend/data/template.yaml, so deleting the stack keeps them.
RETAINED_TABLES=(sentinel_warehouse sentinel_agents sentinel_audit sentinel_executions)

aws_() { aws --region "$REGION" "$@"; }

check_account() {
  local actual
  actual="$(aws sts get-caller-identity --query Account --output text)"
  if [ "$actual" != "$ACCOUNT" ]; then
    echo "These credentials are for account $actual, not $ACCOUNT. Stopping." >&2
    exit 1
  fi
}

stack_status() {
  aws_ cloudformation describe-stacks --stack-name "$1" --query 'Stacks[0].StackStatus' \
    --output text 2>/dev/null || echo "not found"
}

status() {
  check_account
  echo "Stacks:"
  for s in "$API_STACK" "$WORKFLOW_STACK" "$DATA_STACK"; do
    printf '  %-28s %s\n' "$s" "$(stack_status "$s")"
  done
  echo "Retained tables:"
  for t in "${RETAINED_TABLES[@]}"; do
    printf '  %-28s %s\n' "$t" "$(aws_ dynamodb describe-table --table-name "$t" \
      --query 'Table.TableStatus' --output text 2>/dev/null || echo 'not found')"
  done
  printf 'Old grant-all authorizer:      %s\n' "$(aws_ lambda get-function --function-name "$OLD_AUTHORIZER_FN" \
    --query 'Configuration.LastModified' --output text 2>/dev/null | sed 's/^/present, last changed /' \
    || echo 'not found')"
  printf 'Amplify app %s:     %s\n' "$AMPLIFY_APP" "$(aws_ amplify get-app --app-id "$AMPLIFY_APP" \
    --query 'app.defaultDomain' --output text 2>/dev/null || echo 'not found')"
}

lock() {
  check_account
  if ! aws_ lambda get-function --function-name "$OLD_AUTHORIZER_FN" >/dev/null 2>&1; then
    echo "The old authorizer function is not deployed. Nothing to lock."
    return
  fi
  local tmp; tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' RETURN
  mkdir -p "$tmp/backend/api"
  : > "$tmp/backend/__init__.py"; : > "$tmp/backend/api/__init__.py"
  # Same handler path the old function is configured with, but it denies everyone.
  cat > "$tmp/backend/api/demo_authorizer.py" <<'PY'
def authorize(event, context=None):
    return {"principalId": "locked", "policyDocument": {"Version": "2012-10-17",
            "Statement": [{"Action": "execute-api:Invoke", "Effect": "Deny", "Resource": "*"}]}}
PY
  ( cd "$tmp" && zip -qr auth.zip backend )
  aws_ lambda update-function-code --function-name "$OLD_AUTHORIZER_FN" \
    --zip-file "fileb://$tmp/auth.zip" --query 'LastUpdateStatus' --output text
  echo "Locked: the old public API now refuses every call. The hosted UI stops working."
}

delete_all() {
  check_account
  status
  echo
  echo "This permanently deletes the stacks above, the four retained tables and the Amplify app."
  echo "The warehouse data, audit history and admin signing key cannot be recovered."
  read -r -p "Type the account number ($ACCOUNT) to confirm: " c
  [ "$c" = "$ACCOUNT" ] || { echo "Mismatch. Nothing deleted."; exit 1; }

  # API first (it calls the others), data last (the others depend on it).
  for s in "$API_STACK" "$WORKFLOW_STACK" "$DATA_STACK"; do
    if [ "$(stack_status "$s")" = "not found" ]; then echo "$s: already gone"; continue; fi
    echo "Deleting $s ..."
    aws_ cloudformation delete-stack --stack-name "$s"
    aws_ cloudformation wait stack-delete-complete --stack-name "$s"
    echo "$s: deleted"
  done
  for t in "${RETAINED_TABLES[@]}"; do
    if aws_ dynamodb delete-table --table-name "$t" >/dev/null 2>&1; then echo "$t: deleted"
    else echo "$t: already gone"; fi
  done
  if aws_ amplify delete-app --app-id "$AMPLIFY_APP" >/dev/null 2>&1; then echo "Amplify app: deleted"
  else echo "Amplify app: already gone"; fi
  echo "Done. Run '$0 status' to confirm."
}

case "${1:-}" in
  status) status ;;
  lock) lock ;;
  delete) delete_all ;;
  *)
    sed -n '2,15p' "$0" | sed 's/^# \{0,1\}//'
    exit 2 ;;
esac
