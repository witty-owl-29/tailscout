#!/usr/bin/env bash
# Assemble docs/tailscout-demo.mp4: title card + recorded segment + closing
# card, with burned-in captions timed from scripts/video.mjs MARK output.
# Usage: bash scripts/make_video.sh /tmp/ts-video/<recording>.webm
set -euo pipefail
cd "$(dirname "$0")/.."
REC="${1:?usage: make_video.sh <recording.webm>}"
FONT=/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf
FONT_R=/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf
W=/tmp/ts-video-build
mkdir -p "$W" docs

# Title card (4s)
printf 'TailScout' > "$W/t1.txt"
printf 'Autonomous Solana long-tail scout & due-diligence agent' > "$W/t2.txt"
printf 'CoinGecko x Superteam - Long Tail hackathon (AI Agents)' > "$W/t3.txt"
ffmpeg -y -hide_banner -loglevel error -f lavfi -i color=c=0x0b0f14:s=1280x800:r=25:d=4 \
  -vf "drawtext=fontfile=$FONT:textfile=$W/t1.txt:fontsize=96:fontcolor=0xe8eef7:x=(w-text_w)/2:y=250,\
drawtext=fontfile=$FONT_R:textfile=$W/t2.txt:fontsize=30:fontcolor=0x93a5bd:x=(w-text_w)/2:y=380,\
drawtext=fontfile=$FONT_R:textfile=$W/t3.txt:fontsize=24:fontcolor=0x4cc9f0:x=(w-text_w)/2:y=440" \
  -c:v libx264 -pix_fmt yuv420p "$W/title.mp4"

# Closing card (5s)
printf 'TailScout' > "$W/c1.txt"
printf 'github.com/witty-owl-29/tailscout' > "$W/c2.txt"
printf 'Demo: witty-owl-29.github.io/tailscout' > "$W/c3.txt"
printf 'Data by CoinGecko API - Research tooling, not financial advice' > "$W/c4.txt"
ffmpeg -y -hide_banner -loglevel error -f lavfi -i color=c=0x0b0f14:s=1280x800:r=25:d=5 \
  -vf "drawtext=fontfile=$FONT:textfile=$W/c1.txt:fontsize=64:fontcolor=0xe8eef7:x=(w-text_w)/2:y=210,\
drawtext=fontfile=$FONT_R:textfile=$W/c2.txt:fontsize=28:fontcolor=0x4cc9f0:x=(w-text_w)/2:y=320,\
drawtext=fontfile=$FONT_R:textfile=$W/c3.txt:fontsize=28:fontcolor=0x4cc9f0:x=(w-text_w)/2:y=370,\
drawtext=fontfile=$FONT_R:textfile=$W/c4.txt:fontsize=22:fontcolor=0x93a5bd:x=(w-text_w)/2:y=450" \
  -c:v libx264 -pix_fmt yuv420p "$W/closing.mp4"

# Main segment: webm -> mp4 (trim to recorded end)
ffmpeg -y -hide_banner -loglevel error -i "$REC" -t 54.3 \
  -c:v libx264 -pix_fmt yuv420p -r 25 "$W/main.mp4"

cat > "$W/captions.srt" <<'SRT'
1
00:00:04,900 --> 00:00:14,200
TailScout scouts new + trending Solana pools on CoinGecko and ranks due-diligence briefs.

2
00:00:14,200 --> 00:00:22,400
Every memo shows five sub-scores with cited evidence - and hard vetoes that override the number.

3
00:00:22,400 --> 00:00:34,000
Check any token live: CoinGecko data, Solana RPC authority checks, Jupiter price cross-check.

4
00:00:34,000 --> 00:00:39,000
The same scoring engine runs in the browser and in Python - pinned by a parity test.

5
00:00:39,000 --> 00:00:49,300
Watchlist: tokens are re-checked and diffed - drains, authority changes and score drops alert.

6
00:00:49,300 --> 00:00:58,300
Re-check complete: no material change. TailScout never trades and never touches funds.
SRT

printf "file '%s'\nfile '%s'\nfile '%s'\n" "$W/title.mp4" "$W/main.mp4" "$W/closing.mp4" > "$W/list.txt"
ffmpeg -y -hide_banner -loglevel error -f concat -safe 0 -i "$W/list.txt" \
  -vf "subtitles=$W/captions.srt:force_style='FontName=DejaVu Sans,FontSize=20,PrimaryColour=&H00FFFFFF,BackColour=&HAA000000,BorderStyle=4,Alignment=2,MarginV=28'" \
  -c:v libx264 -pix_fmt yuv420p -movflags +faststart docs/tailscout-demo.mp4

ffprobe -hide_banner docs/tailscout-demo.mp4 2>&1 | grep -E "Duration|Stream"
ls -la docs/tailscout-demo.mp4
