#!/bin/bash
# Puts the current version of Photo Editor on GitHub. Stops if a test fails, if something isn't committed, or if a
# photo slipped in. The first run creates the repository, private.
set -euo pipefail
cd "$(dirname "$0")"
NAME=photo-editor
PY=python3
for p in python3 /Library/Frameworks/Python.framework/Versions/*/bin/python3 /opt/homebrew/bin/python3; do
  "$p" -c "import PIL, numpy" 2>/dev/null && { PY="$p"; break; }
done

V=$(sed -n 's/^VERSION = "\(.*\)"/\1/p' server.py)
grep -q "VERSION = '$V'" index.html || { echo "index.html and server.py have different version numbers."; exit 1; }
grep -q "^## $V " CHANGELOG.md && grep -q "Version $V" README.md || { echo "Add version $V to CHANGELOG.md and README.md first."; exit 1; }
[ -z "$(git status --porcelain)" ] || { echo "There are changes that aren't committed yet."; exit 1; }
if git ls-files | grep -vE '^icons/icon-(full-)?[0-9]+\.png$' | grep -iE '\.(jpe?g|png|heic|cr[23]|nef|arw|dng|raf|zip)$|editor-state\.json'; then echo "Those look like photos. Nothing was uploaded."; exit 1; fi
if [ "$(git tag -l "v$V")" ] && [ "$(git rev-list -n1 "v$V")" != "$(git rev-parse HEAD)" ]; then echo "Version $V is already out. Give this one a new number."; exit 1; fi

"$PY" tests/run.py
git tag -l "v$V" | grep -q . || git tag -a "v$V" -m "Version $V"
git remote get-url origin >/dev/null 2>&1 || gh repo create "$NAME" --private --description "Look through a folder of photos, keep the good ones, and make quick fixes. Runs in your browser; your photos never leave your computer." --source . --remote origin
git push -u origin main "v$V"
echo "Version $V is on GitHub: $(gh repo view --json url --jq .url)"
