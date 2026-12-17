# DoubleA code sandbox (R54): one container per Codex run, started by oce-svc (runners/codex.py).
# Codex comes from its pinned npm package (CODEX_VERSION, R88), installed inside the image: no global install on
# the host. Toolchains cover most languages and web stacks.
FROM debian:trixie-slim
ARG CODEX_VERSION=0.177.4
ENV DEBIAN_FRONTEND=noninteractive LANG=C.UTF-8
RUN apt-get update && apt-get install -y --no-install-recommends \
      ca-certificates curl git openssh-client less procps jq ripgrep unzip zip xz-utils file \
      build-essential cmake pkg-config clang \
      python3 python3-venv python3-pip python3-dev \
      nodejs npm \
      golang-go \
      rustc cargo \
      default-jdk-headless maven \
      sqlite3 postgresql-client \
    && rm -rf /var/lib/apt/lists/* \
    && npm install -g --no-fund --no-audit corepack@latest && corepack enable
# Codex's Linux sandbox needs bubblewrap: the npm package ships it as codex-resources/bwrap next to the native
# binary, and Codex looks for it next to its own binary (R87). Without it every command in a code run fails. The
# native binaries (codex and its helpers, e.g. codex-code-mode-host) are copied out and the npm wrapper removed, so
# `codex` is the binary itself.
RUN npm install -g --no-fund --no-audit "@openai/codex@${CODEX_VERSION}" \
    && v="$(find "$(npm root -g)/@openai" -path '*/vendor/*/bin/codex' -type f | head -1)" && test -n "$v" \
    && mkdir /tmp/cx && cp -r "$(dirname "$v")"/. /tmp/cx/ && cp -r "$(dirname "$(dirname "$v")")/codex-resources" /tmp/cx/ \
    && npm uninstall -g @openai/codex \
    && mv /tmp/cx/codex-resources /usr/local/bin/codex-resources && mv /tmp/cx/* /usr/local/bin/ && rmdir /tmp/cx \
    && codex --version | grep -E " ${CODEX_VERSION}$" && test -x /usr/local/bin/codex-resources/bwrap
RUN useradd -m -u 1000 -s /bin/bash agent && mkdir -p /work && chown agent:agent /work
USER agent
WORKDIR /work
ENV PATH=/home/agent/.local/bin:/home/agent/go/bin:/home/agent/.cargo/bin:$PATH \
    GOPATH=/home/agent/go PIP_DISABLE_PIP_VERSION_CHECK=1 NPM_CONFIG_UPDATE_NOTIFIER=false
CMD ["codex", "app-server"]
