#!/usr/bin/env bash
# OpenClaw Enterprise dev tools (R88): the k3d, helm and kubectl versions OCE pins, into the git-ignored .tools/bin.
# No global install: the global kubectl is untouched. Each file is checked against the checksum its project
# publishes next to it; a mismatch stops here and leaves nothing behind. Safe to re-run (keeps verified tools).
set -euo pipefail
cd "$(dirname "$0")/.."
K3D_VERSION="${K3D_VERSION:-v5.8.3}"
HELM_VERSION="${HELM_VERSION:-v3.19.2}"
KUBECTL_VERSION="${KUBECTL_VERSION:-v1.35.0}"
case "$(uname -s)-$(uname -m)" in
  Darwin-arm64) OS=darwin ARCH=arm64 ;;
  Darwin-x86_64) OS=darwin ARCH=amd64 ;;
  Linux-aarch64 | Linux-arm64) OS=linux ARCH=arm64 ;;
  Linux-x86_64) OS=linux ARCH=amd64 ;;
  *) echo "unsupported host $(uname -s)-$(uname -m)" >&2; exit 1 ;;
esac
BIN=.tools/bin
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
mkdir -p "$BIN"

if command -v sha256sum >/dev/null; then SHA=(sha256sum); else SHA=(shasum -a 256); fi
command -v "${SHA[0]}" >/dev/null || { echo "neither sha256sum nor shasum is installed" >&2; exit 1; }
sha() { "${SHA[@]}" "$1" | cut -d' ' -f1; }
fetch() { curl -fsSL --retry 3 -o "$2" "$1"; }
check() { # file expected-sha name
  [[ -n "$2" && "$(sha "$1")" == "$2" ]] || { echo "$3: checksum mismatch, nothing installed" >&2; exit 1; }
}
have() { # no pipe into grep -q: under pipefail an early grep exit would SIGPIPE the tool and force a re-download
  [[ -x "$BIN/$1" ]] || return 1
  local out; out="$("$BIN/$1" $2 2>/dev/null)" || return 1
  [[ "$out" == *"$3"* ]]
}

if have k3d version "${K3D_VERSION}"; then echo "k3d ${K3D_VERSION}: kept"; else
  base="https://github.com/k3d-io/k3d/releases/download/${K3D_VERSION}"
  fetch "$base/k3d-${OS}-${ARCH}" "$TMP/k3d"
  fetch "$base/checksums.txt" "$TMP/k3d.sums"
  check "$TMP/k3d" "$(awk -v f="k3d-${OS}-${ARCH}" '$2 ~ ("(^|/)" f "$") {print $1}' "$TMP/k3d.sums")" k3d
  install -m 755 "$TMP/k3d" "$BIN/k3d" && echo "k3d ${K3D_VERSION}: installed in $BIN"
fi

if have helm version "${HELM_VERSION}"; then echo "helm ${HELM_VERSION}: kept"; else
  tgz="helm-${HELM_VERSION}-${OS}-${ARCH}.tar.gz"
  fetch "https://get.helm.sh/$tgz" "$TMP/$tgz"
  fetch "https://get.helm.sh/$tgz.sha256sum" "$TMP/helm.sum"
  check "$TMP/$tgz" "$(cut -d' ' -f1 "$TMP/helm.sum")" helm
  tar -xzf "$TMP/$tgz" -C "$TMP" "${OS}-${ARCH}/helm"
  install -m 755 "$TMP/${OS}-${ARCH}/helm" "$BIN/helm" && echo "helm ${HELM_VERSION}: installed in $BIN"
fi

if have kubectl "version --client" "${KUBECTL_VERSION}"; then echo "kubectl ${KUBECTL_VERSION}: kept"; else
  base="https://dl.k8s.io/release/${KUBECTL_VERSION}/bin/${OS}/${ARCH}"
  fetch "$base/kubectl" "$TMP/kubectl"
  fetch "$base/kubectl.sha256" "$TMP/kubectl.sum"
  check "$TMP/kubectl" "$(tr -d '[:space:]' < "$TMP/kubectl.sum")" kubectl
  install -m 755 "$TMP/kubectl" "$BIN/kubectl" && echo "kubectl ${KUBECTL_VERSION}: installed in $BIN"
fi
