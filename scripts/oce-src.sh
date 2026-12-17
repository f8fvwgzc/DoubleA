#!/usr/bin/env bash
# OpenClaw Enterprise source (R88): clone the pinned commit into .data/oce/src and build its `occ` CLI.
# Everything stays inside the repo (git-ignored .data/): Go modules and build cache go to .data/oce/go,
# nothing lands in ~/go. Safe to re-run: fetches only when the pinned commit is missing.
set -euo pipefail
cd "$(dirname "$0")/.."
OCE_REPO="${OCE_REPO:-https://github.com/openclaw/openclaw-enterprise.git}"
OCE_COMMIT="${OCE_COMMIT:-96bbb2537e33e623423a412915b837543786dcf5}"
SRC=.data/oce/src
GO_DIR="$PWD/.data/oce/go"

if [[ ! -d "$SRC/.git" ]]; then
  mkdir -p "$(dirname "$SRC")"
  git clone --filter=blob:none --no-checkout "$OCE_REPO" "$SRC"
fi
if ! git -C "$SRC" cat-file -e "${OCE_COMMIT}^{commit}" 2>/dev/null; then
  git -C "$SRC" fetch --filter=blob:none origin
fi
if [[ "$(git -C "$SRC" rev-parse HEAD 2>/dev/null || true)" != "$OCE_COMMIT" ]]; then
  git -C "$SRC" -c advice.detachedHead=false checkout --detach "$OCE_COMMIT"
fi
echo "OCE source: $SRC at ${OCE_COMMIT:0:12}"

mkdir -p "$GO_DIR"
(
  cd "$SRC"
  export GOPATH="$GO_DIR" GOMODCACHE="$GO_DIR/mod" GOCACHE="$GO_DIR/cache" GOTOOLCHAIN=local GOFLAGS=-mod=readonly
  go build -trimpath -o bin/occ ./cmd/occ
)
echo "occ built: $SRC/bin/occ"
