#!/bin/sh
# The database (alore.db) that GitHub Actions uses lives on the private release "alore-state".
#   scripts/state.sh pull   # copy GitHub's database here (to see the latest shortlist locally)
#   scripts/state.sh push   # replace GitHub's database with this one (e.g. the first time)
# Pushing while a GitHub run is in progress would lose that run's changes: check
# `gh run list --workflow alore.yml` first.
set -eu
cd "$(dirname "$0")/.."
TAG="alore-state"

case "${1:-}" in
pull)
    [ -f alore.db ] && cp alore.db "alore.db.bak"
    gh release download "$TAG" --pattern alore.db --dir . --clobber
    echo "Pulled alore.db from GitHub (previous copy kept as alore.db.bak)."
    ;;
push)
    [ -f alore.db ] || { echo "No alore.db here."; exit 1; }
    if ! gh release view "$TAG" >/dev/null 2>&1; then
        gh release create "$TAG" --prerelease --title "Alore state (private data: do not delete)" \
            --notes "Alore's database, used by the GitHub Actions run. Not code; not a release."
    fi
    gh release upload "$TAG" alore.db --clobber
    echo "Pushed alore.db to GitHub."
    ;;
*)
    sed -n '2,6p' "$0"; exit 1
    ;;
esac
