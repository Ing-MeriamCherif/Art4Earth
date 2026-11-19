#!/usr/bin/env bash
# Unpush vision-model from GitHub and push it again without any "Co-Authored-By: Claude" line.
# Only commit messages change: code, files and author stay the same.
#   1. clean the messages locally (vision-model + local backup vision-model-with-data)
#   2. check no Claude line is left (stops before touching GitHub otherwise)
#   3. delete vision-model on GitHub
#   4. push the clean vision-model
set -euo pipefail
cd "/home/jesser/Bureau/workspace storage/HACK4Earth-prep"
[ "$(git symbolic-ref --short HEAD)" = "vision-model" ] || { echo "not on vision-model"; exit 1; }
git diff --quiet && git diff --cached --quiet || { echo "uncommitted changes, commit or stash them first"; git status --short; exit 1; }

echo "== 1. cleaning commit messages locally"
MSG_FILTER="grep -v '^Co-Authored-By: Claude' | git stripspace"
for b in vision-model vision-model-with-data; do
  git show-ref --quiet "refs/heads/$b" || continue
  FILTER_BRANCH_SQUELCH_WARNING=1 git filter-branch --force --msg-filter "$MSG_FILTER" "$b" >/dev/null
  git update-ref -d "refs/original/refs/heads/$b" 2>/dev/null || true
  echo "   $b: $(git log "$b" --format=%B | grep -c 'Co-Authored-By: Claude' || true) Claude line(s) left"
done

echo "== 2. checking"
left=$(git log vision-model --format=%B | grep -c 'Co-Authored-By: Claude' || true)
[ "$left" = "0" ] || { echo "Claude lines remain, stopping before touching GitHub"; exit 1; }
echo "   $(git rev-list --count vision-model) commits, 0 Claude lines"

echo "== 3. deleting vision-model on GitHub"
git push origin --delete vision-model

echo "== 4. pushing the clean vision-model"
git push -u origin vision-model

echo
echo "Done. Check on GitHub: Art4Earth -> branch vision-model -> commits."
echo "Teammates who already pulled vision-model must run:"
echo "  git fetch origin --prune && git checkout vision-model && git reset --hard origin/vision-model"
