#!/usr/bin/env bash
# Last step of a workflow job (if: failure()): a ⚠️ issue on the phone when the job broke before the Python
# code could explain it (setup, network, crash). If Python already raised a clear alarm, nothing more is sent.
set -uo pipefail
[ -f /tmp/ytauto_alarm_sent ] && { echo "alarm already sent by the job"; exit 0; }
ch="${YT_CHANNEL:-system}"
t="⚠️ ${ch}: ${WORKFLOW_NAME} beech me ruk gaya"
run="${GITHUB_SERVER_URL}/${GITHUB_REPOSITORY}/actions/runs/${GITHUB_RUN_ID}"
body="@${GITHUB_REPOSITORY_OWNER} GitHub par '${WORKFLOW_NAME}' (${ch}) beech me ruk gaya. Ye setup, network ya system ki galti hai. Agli koshish apne aap hogi; do baar lagatar ho to Claude se ye issue dikhakar check karwa lein.

Run: ${run}"
n=$(gh issue list -R "$GITHUB_REPOSITORY" --label problem --state open --limit 50 --json number,title \
      -q ".[] | select(.title==\"$t\") | .number" | head -1)
if [ -n "$n" ]; then
  gh issue comment "$n" -R "$GITHUB_REPOSITORY" -b "Phir hua. Run: ${run}"
else
  gh issue create -R "$GITHUB_REPOSITORY" -t "$t" -b "$body" -l problem
fi
