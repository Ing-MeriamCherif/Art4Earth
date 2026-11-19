#!/usr/bin/env bash
# Remove heavy data (images, rasters, zips, weights) from the history of branch vision-model,
# keeping every file on disk. Code, notebook, docs, labels and small vector data stay in git.
#
# Safe by design:
#   - a backup branch "vision-model-with-data" keeps the full old history (local only)
#   - the rewrite runs while HEAD points at the backup branch, so git never deletes
#     working-tree files; at the end only the index is reset (git reset), not the files
#   - nothing is pushed
set -euo pipefail
cd "/home/jesser/Bureau/workspace storage/HACK4Earth-prep"
[ "$(git symbolic-ref --short HEAD)" = "vision-model" ] || { echo "not on vision-model"; exit 1; }
git show-ref --quiet refs/heads/vision-model-with-data && { echo "backup branch already exists, stopping"; exit 1; }
CO="Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"

HEAVY=(
  dataset/highres/tiles dataset/highres/overview.jpg
  dataset/sentinel2 dataset/dem dataset/chirps
  dataset/yolo_jessour/images dataset/yolo_jessour.zip
  dataset/clahe_test
  "images to review by teammates/01_labelled" "images to review by teammates/02_background"
  kaggle/upload kaggle/jessour-yolo.zip
  models/yolov8n.pt
)

echo "== 1. commit pending code changes"
git add kaggle/build_kaggle_package.py kaggle/train_jessour_yolov8.ipynb scripts/git/strip_heavy_files.sh
git commit -q -m "refactor(kaggle): merge notebook into 2 cells (dependencies, logic)" -m "$CO"
git add .gitignore
git commit -q -m "chore: keep heavy data (images, rasters, zips, weights) out of git" -m "$CO"

echo "== 2. set the rebuilt zip aside so the tree is clean (restored at the end)"
KEEP="$(mktemp -d)"
cp kaggle/jessour-yolo.zip "$KEEP/" 2>/dev/null || true
git checkout -- kaggle/jessour-yolo.zip 2>/dev/null || true
git diff --quiet && git diff --cached --quiet || { echo "working tree not clean, stopping"; git status --short; exit 1; }

echo "== 3. backup branch + move HEAD there (no file is touched)"
git branch vision-model-with-data
git symbolic-ref HEAD refs/heads/vision-model-with-data

echo "== 4. rewrite vision-model without the heavy paths"
QUOTED=$(printf "'%s' " "${HEAVY[@]}")
FILTER_BRANCH_SQUELCH_WARNING=1 git filter-branch --force --prune-empty \
  --index-filter "git rm -r -q --cached --ignore-unmatch -- $QUOTED" vision-model

echo "== 5. back to vision-model, index only (files stay on disk)"
git symbolic-ref HEAD refs/heads/vision-model
git reset -q
cp "$KEEP/jessour-yolo.zip" kaggle/ 2>/dev/null || true
git update-ref -d refs/original/refs/heads/vision-model 2>/dev/null || true

echo "== result"
echo "commits on vision-model: $(git rev-list --count vision-model)"
echo "tracked size: $(git ls-files -z | xargs -0 du -cb | tail -1 | cut -f1 | numfmt --to=iec)"
echo "pushable objects: $(git rev-list --objects vision-model | cut -d' ' -f1 | git cat-file --batch-check='%(objectsize)' | awk '{s+=$1} END{print s}' | numfmt --to=iec)"
echo "files still on disk: $(ls dataset/highres/tiles | wc -l) tiles, models: $(ls models)"
echo "untracked (should be empty):"; git status --short | head
echo
echo "Push code only with:  git push -u origin vision-model"
echo "Never 'git push --all': it would also send the backup branch with the data."
