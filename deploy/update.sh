#!/usr/bin/env bash
#
# Brings the website on this server up to date. Run by mate-update.timer every hour, and by hand
# when wanted.
#
# Usage:
#   deploy/update.sh [--force]
#
# It fetches the newest commit of this repository, rebuilds the builder image if its Dockerfile
# or requirements changed, makes sure the web server is running, and runs deploy/publish.py in
# the builder. --force is passed to publish.py and builds even if nothing has changed.
#
# Exit status: that of publish.py, or non-zero if an earlier step failed.

set -euo pipefail

# The whole script is inside main() so that bash has read all of it before "git pull" can
# replace this file.
main() {
  local repo_dir status
  repo_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
  cd "${repo_dir}"

  # Two runs at once would build into the same folders.
  exec 9>"${repo_dir}/deploy/.update.lock"
  if ! flock --nonblock 9; then
    echo "another update is running" >&2
    return 1
  fi

  git pull --ff-only --quiet

  SITE_COMMIT="$(git rev-parse HEAD)"
  BUILD_UID="$(id -u)"
  BUILD_GID="$(id -g)"
  export SITE_COMMIT BUILD_UID BUILD_GID

  cd "${repo_dir}/deploy"
  docker compose --profile build build --quiet builder
  docker compose up --detach --quiet-pull web

  status=0
  docker compose --profile build run --rm builder "$@" || status=$?
  return "${status}"
}

main "$@"; exit
