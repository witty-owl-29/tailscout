#!/usr/bin/env bash
# Publish tailscout/static to the gh-pages branch (GitHub Pages demo).
# Usage: bash scripts/publish_pages.sh
set -euo pipefail
cd "$(dirname "$0")/.."
WT=$(mktemp -d)
git worktree add --detach "$WT" >/dev/null 2>&1 || true
git -C "$WT" checkout --orphan gh-pages >/dev/null 2>&1 || git -C "$WT" checkout gh-pages >/dev/null 2>&1
git -C "$WT" rm -rf . >/dev/null 2>&1 || true
cp -r tailscout/static/. "$WT"/
touch "$WT/.nojekyll"
git -C "$WT" add -A
git -C "$WT" commit -q -m "Publish TailScout demo (static snapshot + in-browser live check)" || echo "nothing to publish"
git -C "$WT" push -f origin gh-pages
git worktree remove --force "$WT"
echo "Published: https://witty-owl-29.github.io/tailscout/"
