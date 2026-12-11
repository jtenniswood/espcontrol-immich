#!/usr/bin/env bash
# Docker may run outside the self-hosted runner container. Copy files instead of
# bind-mounting a runner-only path that the Docker daemon cannot see.
set -euo pipefail
hassfest_log=$(mktemp)
hassfest_container=""
cleanup() {
    rm -f "$hassfest_log"
    if [[ -n "$hassfest_container" ]]; then
        docker rm -f "$hassfest_container" >/dev/null
    fi
}
trap cleanup EXIT
hassfest_container=$(docker create ghcr.io/home-assistant/hassfest)
docker cp custom_components "$hassfest_container:/github/workspace/custom_components"
docker start --attach "$hassfest_container" 2>&1 | tee "$hassfest_log"
test "$(docker inspect --format '{{.State.ExitCode}}' "$hassfest_container")" = 0

# The HACS default-list workflow treats Hassfest brand warnings as failures.
if grep -Fq '[WARNING] [BRAND_IMAGES]' "$hassfest_log"; then
    exit 1
fi
