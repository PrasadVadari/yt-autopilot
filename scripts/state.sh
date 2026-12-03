#!/usr/bin/env bash
# Keeps the database + small JSON files between cloud runs on the `state` branch (no videos, no secrets).
#   scripts/state.sh restore   |   scripts/state.sh save
set -euo pipefail
cmd="${1:-}"
if [ "$cmd" = "restore" ]; then
  if git ls-remote --exit-code --heads origin state > /dev/null 2>&1; then
    git fetch -q --depth 1 origin state
    rm -rf .state && mkdir .state
    git archive FETCH_HEAD | tar -x -C .state
    mkdir -p data work
    cp -r .state/data/. data/ 2>/dev/null || true
    cp -r .state/work/. work/ 2>/dev/null || true
    echo "state restored: $(ls work | wc -l) video folders"
  else
    echo "no state branch yet (first run)"
  fi
elif [ "$cmd" = "save" ]; then
  out=.state-save
  rm -rf "$out" && mkdir -p "$out/data" "$out/work"
  cp data/*.db "$out/data/" 2>/dev/null || true
  cp data/*.json "$out/data/" 2>/dev/null || true
  for d in work/video_*; do
    [ -d "$d" ] || continue
    mkdir -p "$out/$d"
    cp "$d"/*.json "$d"/*.srt "$out/$d/" 2>/dev/null || true
  done
  printf 'Automatic state of YT Autopilot (database + metadata). Do not edit.\n' > "$out/README.md"
  cd "$out"
  git init -q
  git checkout -q -b state
  git add -A
  git -c user.name="yt-autopilot-bot" -c user.email="41898282+github-actions[bot]@users.noreply.github.com" \
      commit -q -m "state $(date -u +%Y-%m-%dT%H:%M:%SZ)"
  git push -q -f "https://x-access-token:${GITHUB_TOKEN}@github.com/${GITHUB_REPOSITORY}.git" state
  echo "state saved"
else
  echo "usage: state.sh restore|save"; exit 2
fi
