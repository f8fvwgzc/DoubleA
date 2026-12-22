# oce-svc for Kubernetes (R91, services/oce-svc/docs/OCE-API.md#deploy). Build context: the repository root.
#   docker build -f services/oce-svc/Dockerfile -t <registry>/oce-svc:<tag> .
# Codex does not run in here: each coding task gets its own Pod with the image of infra/local/sandbox/Dockerfile.
FROM python:3.15.2-slim AS build
COPY --from=ghcr.io/astral-sh/uv:0.11 /uv /usr/local/bin/uv
ARG TARGETARCH
ARG KUBECTL_VERSION=v1.35.0
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PROJECT_ENVIRONMENT=/venv UV_PYTHON_DOWNLOADS=never
WORKDIR /src
# kubectl starts and talks to the sandbox Pods; checked against the checksum its project publishes
RUN python - <<PY
import hashlib, os, urllib.request
base = "https://dl.k8s.io/release/${KUBECTL_VERSION}/bin/linux/${TARGETARCH}/kubectl"
data = urllib.request.urlopen(base, timeout=300).read()
assert hashlib.sha256(data).hexdigest() == urllib.request.urlopen(base + ".sha256", timeout=60).read().decode().strip()
open("/usr/local/bin/kubectl", "wb").write(data)
os.chmod("/usr/local/bin/kubectl", 0o755)
PY
COPY pyproject.toml uv.lock ./
COPY libs/common libs/common
COPY services/oce-svc/pyproject.toml services/oce-svc/pyproject.toml
COPY services/work-svc/pyproject.toml services/work-svc/pyproject.toml
COPY services/context-svc/pyproject.toml services/context-svc/pyproject.toml
RUN uv sync --frozen --no-dev --no-editable --package oce-svc

FROM python:3.15.2-slim
RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates tini && rm -rf /var/lib/apt/lists/* \
 && useradd -u 1000 -m app && install -d -o 1000 -g 1000 /var/lib/oce
COPY --from=build /usr/local/bin/kubectl /usr/local/bin/kubectl
COPY --from=build /venv /venv
WORKDIR /srv
COPY services/oce-svc/alembic.ini ./
COPY services/oce-svc/migrations ./migrations
COPY services/oce-svc/app ./app
RUN chmod -R go+rX /srv  # a checkout made with a strict umask
ENV PATH=/venv/bin:$PATH PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 OCE_RUNS_DIR=/var/lib/oce/runs
# 1000 is also the user of the sandbox image: both write in the runs folder
USER 1000
EXPOSE 8102
ENTRYPOINT ["tini", "--"]
# h11: the other parser (httptools) holds request headers without a limit, and code in a sandbox may connect to us
# keep-alive: longer than clients and load balancers keep a connection, or they send a call into one that just closed
# lame duck: goes on taking calls until the cluster sends them elsewhere. The timeout: an open event stream must not keep a
# stopping service from handing over its runs
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8102", "--http", "h11", "--timeout-keep-alive", "75", \
     "--timeout-lame-duck", "5", "--timeout-graceful-shutdown", "3"]
