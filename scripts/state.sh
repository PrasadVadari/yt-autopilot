#!/usr/bin/env bash
# Keeps the database + small JSON files between cloud runs on a state branch (no videos, no secrets).
#   scripts/state.sh restore|save [channel-id]
# The first channel (dhande) uses branch `state` and data/, work/ (unchanged since v1).
# Every other channel uses branch `state-<id>` and data/<id>/, work/<id>/.
set -euo pipefail
cmd="${1:-}"
ch="${2:-${YT_CHANNEL:-dhande}}"
case "$ch" in *[!a-z0-9-]*|"") echo "bad channel id: $ch"; exit 2;; esac
if [ "$ch" = "dhande" ]; then branch=state; sub=""; else branch="state-$ch"; sub="/$ch"; fi
data="data$sub"; work="work$sub"
if [ "$cmd" = "restore" ]; then
  if git ls-remote --exit-code --heads origin "$branch" > /dev/null 2>&1; then
    git fetch -q --depth 1 origin "$branch"
    rm -rf .state && mkdir .state
    git archive FETCH_HEAD | tar -x -C .state
    mkdir -p "$data" "$work"
    cp -r .state/data/. "$data/" 2>/dev/null || true
    cp -r .state/work/. "$work/" 2>/dev/null || true
    echo "state restored ($branch): $(ls "$work" | grep -c '^video_' || true) video folders"
  else
    mkdir -p "$data" "$work"
    echo "no $branch branch yet (first run)"
  fi
elif [ "$cmd" = "save" ]; then
  out=.state-save
  rm -rf "$out" && mkdir -p "$out/data" "$out/work"
  cp "$data"/*.db "$out/data/" 2>/dev/null || true
  cp "$data"/*.json "$out/data/" 2>/dev/null || true
  for d in "$work"/video_*; do
    [ -d "$d" ] || continue
    name=$(basename "$d")
    mkdir -p "$out/work/$name"
    cp "$d"/*.json "$d"/*.srt "$out/work/$name/" 2>/dev/null || true
  done
  printf 'Automatic state of YT Autopilot channel %s (database + metadata). Do not edit.\n' "$ch" > "$out/README.md"
  cd "$out"
  git init -q
  git checkout -q -b "$branch"
  git add -A
  git -c user.name="yt-autopilot-bot" -c user.email="41898282+github-actions[bot]@users.noreply.github.com" \
      commit -q -m "state $ch $(date -u +%Y-%m-%dT%H:%M:%SZ)"
  if [ "${STATE_DRY_RUN:-}" = "1" ]; then git ls-files; echo "dry run: would push $branch"; exit 0; fi
  git push -q -f "https://x-access-token:${GITHUB_TOKEN}@github.com/${GITHUB_REPOSITORY}.git" "$branch"
  echo "state saved ($branch)"
else
  echo "usage: state.sh restore|save [channel-id]"; exit 2
fi
