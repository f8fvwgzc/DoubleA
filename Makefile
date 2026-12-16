# Always target the local Docker Desktop cluster, never the current kubectl context.
KCTX ?= docker-desktop
K := kubectl --context $(KCTX) -n doublea
TAG ?= dev


.PHONY: load infra secrets build deploy up status admin agentic-on agentic-off openai-key openapi logs ingress

secrets:
	KCTX=$(KCTX) ./scripts/secrets.sh

infra:
	kubectl --context $(KCTX) apply -f k8s/namespace.yaml
	KCTX=$(KCTX) ./scripts/secrets.sh
	$(K) apply -f k8s/flags.yaml -f k8s/infra/

build:
	docker build -t doublea/work-svc:$(TAG) -f services/Dockerfile.python --build-arg SVC=work-svc .
	docker build -t doublea/context-svc:$(TAG) -f services/Dockerfile.python --build-arg SVC=context-svc .
	docker build -t doublea/oce-svc:$(TAG) -f services/Dockerfile.python --build-arg SVC=oce-svc .
	docker build -t doublea/web:$(TAG) -f web/Dockerfile web
	$(MAKE) load

# Docker Desktop (kind) cannot see local images: copy them into the node's containerd.
load:
	for i in work-svc context-svc oce-svc web; do docker save doublea/$$i:$(TAG) | docker exec -i desktop-control-plane ctr -n k8s.io images import --digests - ; done

deploy:
	$(K) create configmap openclaw-config --from-file=openclaw.json=k8s/apps/openclaw.json5 --dry-run=client -o yaml | $(K) apply -f -
	$(K) apply -f k8s/apps/
	$(K) rollout restart deploy/work-svc deploy/context-svc deploy/oce-svc deploy/web

up: infra build deploy

status:
	$(K) get pods,svc,ingress

# Show the seeded admin login (platform_admin + workspace_owner)
admin:
	@echo "email:    $$($(K) get secret doublea-admin -o jsonpath='{.data.email}' | base64 -d)"
	@echo "password: $$($(K) get secret doublea-admin -o jsonpath='{.data.password}' | base64 -d)"

agentic-on:
	$(K) patch configmap doublea-flags -p '{"data":{"NON_AGENTIC":"false"}}'
	$(K) rollout restart deploy/work-svc deploy/oce-svc

agentic-off:
	$(K) patch configmap doublea-flags -p '{"data":{"NON_AGENTIC":"true"}}'
	$(K) rollout restart deploy/work-svc deploy/oce-svc

openai-key:
	KCTX=$(KCTX) ./scripts/set-openai-key.sh

# Regenerate the TypeScript API types from work-svc's OpenAPI schema
openapi:
	docker run --rm doublea/work-svc:$(TAG) python -c "import json,app.main as m; print(json.dumps(m.app.openapi()))" > web/openapi/work-svc.json
	cd web && npm run gen:api

logs:
	$(K) logs -f deploy/$(svc)
