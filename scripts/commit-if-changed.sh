#!/usr/bin/env bash
# Commit package metadata when it changed, then push it.
# Usage: commit-if-changed.sh <remote> <refspec>
set -euo pipefail

remote=${1:?remote required}
refspec=${2:?refspec required}

git config user.name cyole
git config user.email i@cyole.me

if git diff --quiet -- PKGBUILD .SRCINFO README.md; then
  echo "No package changes to commit."
  if [ -n "${GITHUB_OUTPUT:-}" ]; then
    echo "pushed=false" >> "$GITHUB_OUTPUT"
  fi
  exit 0
fi

version=$(awk -F= '/^pkgver=/{print $2; exit}' PKGBUILD)
git add PKGBUILD .SRCINFO README.md
git commit -m "chore: bump kodo-browser-bin to ${version}"
git push "$remote" "$refspec"

if [ -n "${GITHUB_OUTPUT:-}" ]; then
  echo "pushed=true" >> "$GITHUB_OUTPUT"
  echo "version=${version}" >> "$GITHUB_OUTPUT"
fi
