# syntax=docker/dockerfile:1
# DoubleA frontend: Vite build -> nginx (static files + same-origin /api proxy). See nginx.conf.
#   docker build --build-arg GIT_SHA=$(git rev-parse --short HEAD) -t doublea-frontend frontend
#   docker run -p 8080:8080 -e WORK_SVC_UPSTREAM=work-svc:8100 doublea-frontend
FROM node:24-alpine AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN --mount=type=cache,target=/root/.npm npm ci --no-fund --no-audit
COPY . .
# Build id for /version.json and the deploy check (src/lib/deploy.ts): <version>+<sha>.<sources hash>.
# Without it: "nogit" plus a hash of the sources (the image has no git; see vite.config.ts).
ARG GIT_SHA
ENV GIT_SHA=$GIT_SHA
# Typecheck + build, put the inline-script hash into the CSP, then drop source maps
# (upload dist/**/*.map to an error tracker before the delete; release = dist/version.json).
RUN npm run build \
 && sed "s|__CSP_SCRIPT_HASHES__|$(node scripts/csp-hashes.mjs dist/index.html)|" nginx.conf > /tmp/default.conf.template \
 && ! grep -q "__CSP_SCRIPT_HASHES__" /tmp/default.conf.template \
 && find dist -name '*.map' -delete

# nginxinc/nginx-unprivileged is no longer maintained; nginx/nginx-unprivileged is. Pin a digest in CI.
# Runs as uid 101 on :8080. The entrypoint renders /etc/nginx/templates/*.template into conf.d with
# envsubst (only WORK_SVC_* variables). With a read-only root filesystem, mount an emptyDir at
# /etc/nginx/conf.d and /tmp.
FROM nginx/nginx-unprivileged:1.30-alpine
ENV WORK_SVC_UPSTREAM=work-svc:8100 \
    NGINX_ENVSUBST_FILTER=^WORK_SVC_
COPY --from=build /tmp/default.conf.template /etc/nginx/templates/default.conf.template
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=3s CMD wget -qO- http://127.0.0.1:8080/healthz || exit 1
