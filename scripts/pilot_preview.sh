#!/usr/bin/env bash
# Pushes a few frames, the thumbnail and the script of the latest pilot video to the orphan branch
# "pilot-previews", so Claude can look at the result without downloading the video.
set -euo pipefail
ch="${YT_CHANNEL:-dhande}"; if [ "$ch" = "dhande" ]; then base=work; else base="work/$ch"; fi
if [ -n "${VIDEO_ID:-}" ]; then wd="$base/video_$(printf %04d "$VIDEO_ID")"; else wd=$(ls -d "$base"/video_* | sort | tail -1); fi
out=$(mktemp -d)
dur=$(ffprobe -v error -show_entries format=duration -of csv=p=0 "$wd/final.mp4")
for pct in 2 8 15 25 35 45 55 65 75 85 95; do
  t=$(python3 -c "print(round($dur*$pct/100,2))")
  ffmpeg -loglevel error -y -ss "$t" -i "$wd/final.mp4" -frames:v 1 -vf scale=960:-2 "$out/frame_$(printf %02d $pct).jpg"
done
cp "$wd/thumbnail.jpg" "$wd/script.json" "$wd/seo.json" "$wd/pilot_report.json" "$out/" 2>/dev/null || true
cp "$wd/voice.json" "$wd/inspection.json" "$out/" 2>/dev/null || true
cp "$wd"/art/react_*.jpg "$out/" 2>/dev/null || true   # 16 Dec: new host reaction pictures, kept for later videos
# a small copy of the whole video to watch (720p)
ffmpeg -loglevel error -y -i "$wd/final.mp4" -vf scale=1280:-2 -c:v libx264 -preset veryfast -crf 30 \
  -c:a aac -b:a 96k -movflags +faststart "$out/preview.mp4" || true
cp data/claude_usage.jsonl "$out/" 2>/dev/null || true
# 22 Dec: the Shorts too (classic and the HyperFrames one), small copies to watch
for s in "$wd"/short_*/; do
  n=$(basename "$s")
  for f in short.mp4 short_hf.mp4 short_classic.mp4; do
    [ -f "$s$f" ] && ffmpeg -loglevel error -y -i "$s$f" -vf scale=720:-2 -c:v libx264 -preset veryfast -crf 30 \
      -c:a aac -b:a 96k -movflags +faststart "$out/${n}_${f}" || true
    # 23 Dec: the full-quality Short too (to watch on the phone), when it fits GitHub's file limit
    if [ -f "$s$f" ] && [ "$(stat -c %s "$s$f")" -lt 90000000 ]; then cp "$s$f" "$out/${n}_full_${f}"; fi
  done
done
cd "$out"
git init -q
br=pilot-previews; [ "$ch" = "dhande" ] || br="pilot-previews-$ch"   # parallel pilots must not overwrite each other
[ -n "${PREVIEW_BRANCH:-}" ] && br="$PREVIEW_BRANCH"   # 14 Dec: real videos too, so Claude can check them
git checkout -q -b "$br"
git add -A
git -c user.name="ytauto-bot" -c user.email="ytauto-bot@users.noreply.github.com" commit -q -m "pilot preview $(date -u +%FT%TZ)"
git push -q -f "https://x-access-token:${GITHUB_TOKEN}@github.com/${GITHUB_REPOSITORY}.git" "$br"
