#!/usr/bin/env bash
# Run the solver CLI inside the same pinned linux/arm64 image the Lambdas use, so plan hashes match AWS exactly.
#   scripts/solve-in-container.sh solve wedding.json -o plan.json --seeds 1,2,3
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
docker build -q --platform linux/arm64 -t shaadi-solver:local "$root/solver" >/dev/null
exec docker run --rm --platform linux/arm64 -e PYTHONPATH=/var/task -v "$PWD:/w" -w /w \
  --entrypoint python3 shaadi-solver:local -m shaadi "$@"
