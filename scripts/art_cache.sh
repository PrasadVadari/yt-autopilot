#!/usr/bin/env bash
# 17 Dec: keep each video's AI pictures, so a video that must be re-made for a NON-picture reason (e.g. Gemini
# repeating a passage) can be rebuilt WITHOUT spending the free Cloudflare budget again.
#   scripts/art_cache.sh save     -> pushes work/<ch>/video_NNNN/art/*.jpg to branch art-cache-<ch> (last 3 videos)
#   scripts/art_cache.sh restore  -> copies them back, only if script.json is unchanged (same beats = same pictures)
set -euo pipefail
mode="$1"
ch="${YT_CHANNEL:?}"; base="work/$ch"
[ -n "${VIDEO_ID:-}" ] || { echo "art cache: no VIDEO_ID"; exit 0; }
vdir="video_$(printf %04d "$VIDEO_ID")"; wd="$base/$vdir"; br="art-cache-$ch"
url="${ART_CACHE_URL:-https://x-access-token:${GITHUB_TOKEN:-}@github.com/${GITHUB_REPOSITORY:-}.git}"
tmp=$(mktemp -d)
if git ls-remote --exit-code --heads "$url" "$br" >/dev/null 2>&1; then
  git -C "$tmp" init -q && git -C "$tmp" fetch -q --depth 1 "$url" "$br" && git -C "$tmp" checkout -q FETCH_HEAD
fi
# the picture plan only: scene ids + each beat's at/type/word/scene text (img paths etc. are added during the run)
hash_of() { [ -f "$1" ] && python3 -c "
import hashlib, json, sys
d = json.load(open(sys.argv[1]))
plan = [[sc.get('id'), [[b.get(k) for k in ('at', 'type', 'word', 'scene', 'hook', 'keep')] for b in sc.get('beats') or [] if isinstance(b, dict)]] for sc in d.get('scenes') or []]
print(hashlib.sha1(json.dumps(plan).encode()).hexdigest())" "$1" || echo none; }
if [ "$mode" = restore ]; then
  if [ -d "$tmp/$vdir" ] && [ "$(cat "$tmp/$vdir/script.sha" 2>/dev/null)" = "$(hash_of "$wd/script.json")" ]; then
    mkdir -p "$wd/art" && cp "$tmp/$vdir"/*.jpg "$wd/art/" && echo "art cache: restored $(ls "$tmp/$vdir"/*.jpg | wc -l) pictures for $vdir"
  else
    echo "art cache: nothing usable for $vdir (none saved or the script changed)"
  fi
  exit 0
fi
# save
ls "$wd"/art/*.jpg >/dev/null 2>&1 || { echo "art cache: no pictures in $wd/art"; exit 0; }
rm -rf "$tmp/$vdir" && mkdir -p "$tmp/$vdir"
cp "$wd"/art/*.jpg "$tmp/$vdir/" && rm -f "$tmp/$vdir"/thumb*.jpg
hash_of "$wd/script.json" > "$tmp/$vdir/script.sha"
# keep only the 3 newest videos
ls -d "$tmp"/video_* 2>/dev/null | sort | head -n -3 | xargs -r rm -rf
out=$(mktemp -d); cp -r "$tmp"/video_* "$out/"; cd "$out"
git init -q && git checkout -q -b "$br" && git add -A
git -c user.name=ytauto-bot -c user.email=ytauto-bot@users.noreply.github.com commit -q -m "art cache $vdir $(date -u +%FT%TZ)"
git push -q -f "$url" "$br" && echo "art cache: saved $(ls "$out/$vdir"/*.jpg | wc -l) pictures of $vdir"
