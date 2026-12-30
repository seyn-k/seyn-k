#!/usr/bin/env bash
# Regenerate one section and push it. Several workflows may push at once, so on a
# rejected push we start again from the newest main instead of merging.
set -euo pipefail
section="$1"
branch="${GITHUB_REF_NAME:-main}"
git config user.name "github-actions[bot]"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"

for attempt in 1 2 3 4 5 6; do
  git fetch -q origin "$branch"
  git reset -q --hard "origin/$branch"
  python3 -B scripts/update_profile.py --only "$section" ${PROFILE_DATA:+--data "$PROFILE_DATA"}
  git add README.md assets
  if git diff --cached --quiet; then echo "Nothing changed."; exit 0; fi
  git commit -q -m "chore(profile): refresh $section"
  if git push -q origin "HEAD:$branch"; then echo "Pushed $section."; exit 0; fi
  echo "::warning::push rejected (attempt $attempt), retrying"
  sleep $((RANDOM % 10 + attempt * 2))
done
echo "::error::could not push after 6 attempts"
exit 1
