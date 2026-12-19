#!/usr/bin/env bash
# deploy.sh — pull the latest Quicksilver and restart what changed.
#
#   ./deploy.sh            pull, reinstall Python packages if a requirements
#                          file changed, restart hg_ui and hg_agent
#   ./deploy.sh ui         only hg_ui      (e.g. in Termux)
#   ./deploy.sh agent      only hg_agent   (e.g. in the Fedora proot)
#   ./deploy.sh --check    show what would come in, change nothing
#   ./deploy.sh --no-restart   pull and install only (qs-deploy uses this, then
#                          restarts the runit services from the Termux host)
#
# If the apps run as runit services (ops/termux/install-services.sh), run
# `qs-deploy` on the Termux host instead: it calls this inside the proot and
# then restarts the services with sv.
#
# Safe to run any time: your notes, config and logs live in ~/.quicksilver,
# not in this folder, and the pull is fast-forward only, so it refuses rather
# than merges if this checkout was edited by hand.
set -euo pipefail
cd "$(dirname "$0")"
WHAT="${1:-all}"
RESTART=1
if [ "$WHAT" = "--no-restart" ]; then WHAT=all; RESTART=0; fi

git fetch --quiet origin
BRANCH="$(git rev-parse --abbrev-ref HEAD)"
OLD="$(git rev-parse HEAD)"
NEW="$(git rev-parse "origin/$BRANCH")"

if [ "$OLD" = "$NEW" ]; then
  echo "Already up to date on $BRANCH ($(git log -1 --format='%h %s'))."
  [ "$WHAT" = "--check" ] && exit 0
else
  echo "Incoming on $BRANCH:"
  git log --format='  %h %s' "$OLD..$NEW"
  [ "$WHAT" = "--check" ] && exit 0
  git pull --ff-only --quiet origin "$BRANCH"
fi

changed() { [ "$OLD" != "$NEW" ] && ! git diff --quiet "$OLD" "$NEW" -- "$1"; }
pipi() {  # pip install, adding --break-system-packages only where pip asks for it
  python3 -m pip install -q -r "$1" 2>/dev/null || python3 -m pip install -q --break-system-packages -r "$1"
}

if [ "$WHAT" = "all" ] || [ "$WHAT" = "ui" ]; then
  if changed hg_ui/requirements.txt; then echo "hg_ui: packages changed, installing"; pipi hg_ui/requirements.txt; fi
  [ "$RESTART" = 1 ] && { echo "hg_ui: restarting"; ./hg_ui/bin/hg_ui restart; }
fi
if [ "$WHAT" = "all" ] || [ "$WHAT" = "agent" ]; then
  if changed hg_agent/requirements.txt; then echo "hg_agent: packages changed, installing"; pipi hg_agent/requirements.txt; fi
  [ "$RESTART" = 1 ] && { echo "hg_agent: restarting"; ./hg_agent/bin/hg_agent restart; }
fi
echo "Done: $(git log -1 --format='%h %s')"
