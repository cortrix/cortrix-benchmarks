#!/usr/bin/env bash
# Start the Cortrix CE server that the application stores and retrieves from, using the Docker Compose
# stack that ships with a checkout of cortrix/cortrix (the CE Quick Start), plus one override file that
# sets the retrieval candidate limits the application expects (see docker-compose.override.yml).
#
#   CORTRIX_REPO_DIR       path to a checkout of https://github.com/cortrix/cortrix (required; use any commit you want to measure)
#   CORTRIX_HTTP_PORT      host port of the Cortrix API on 127.0.0.1 (default 19460)
#   CORTRIX_COMPOSE_PROJECT  Docker Compose project name (default pm-review-core)
#   CORTRIX_IMAGE          tag of the image this stack builds (default cortrix-pm-review:local)
#
# The first start builds the image and downloads about 1.2 GB of model files, which can take several minutes.
# Stop it with: docker compose -p "$CORTRIX_COMPOSE_PROJECT" -f "$CORTRIX_REPO_DIR/deploy/docker-compose.yml" down
set -euo pipefail
repo="${CORTRIX_REPO_DIR:?set CORTRIX_REPO_DIR to a checkout of cortrix/cortrix}"
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export CORTRIX_HTTP_PORT="${CORTRIX_HTTP_PORT:-19460}"
export CORTRIX_SOURCE_REVISION="$(git -C "$repo" rev-parse HEAD)"
project="${CORTRIX_COMPOSE_PROJECT:-pm-review-core}"
docker compose -p "$project" -f "$repo/deploy/docker-compose.yml" -f "$here/docker-compose.override.yml" up --build --wait
curl -fsS "http://127.0.0.1:${CORTRIX_HTTP_PORT}/api/v1/system/health/ready"
echo
