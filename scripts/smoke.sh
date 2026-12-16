#!/usr/bin/env bash
# End-to-end API check against work-svc. Usage: scripts/smoke.sh [base_url]
# Default base: port-forward to work-svc on :18000 (started and stopped by this script).
set -euo pipefail
CTX="${KCTX:-docker-desktop}"
k() { kubectl --context "$CTX" -n doublea "$@"; }
BASE="${1:-}"
if [ -z "$BASE" ]; then
  k port-forward svc/work-svc 18000:8000 >/dev/null 2>&1 &
  PF=$!; trap 'kill $PF' EXIT; sleep 2; BASE=http://localhost:18000
fi
API="$BASE/api/v1"
EMAIL=$(k get secret doublea-admin -o jsonpath='{.data.email}' | base64 -d)
PASS=$(k get secret doublea-admin -o jsonpath='{.data.password}' | base64 -d)
j() { curl -sS -H 'content-type: application/json' "$@"; }
ok() { echo "  ok  $*"; }

echo "1. config"; j "$API/config" | jq -c '{non_agentic, statuses}'

echo "2. login -> role picker"
LOGIN=$(j -d "{\"email\":\"$EMAIL\",\"password\":\"$PASS\"}" "$API/auth/login")
echo "$LOGIN" | jq -c '{needs_role_selection, roles: [.roles[].label]}'
SEL=$(echo "$LOGIN" | jq -r .selection_token)
WS=$(echo "$LOGIN" | jq -r '.roles[] | select(.role=="workspace_owner") | .workspace_id')

echo "3. pick platform_admin"
PA=$(j -d "{\"selection_token\":\"$SEL\",\"role\":\"platform_admin\"}" "$API/auth/select-role" | jq -r .access_token)
j -H "authorization: Bearer $PA" "$API/admin/users" | jq -c '[.[].email]'
echo "   selection token is one-time:"; j -d "{\"selection_token\":\"$SEL\",\"role\":\"platform_admin\"}" "$API/auth/select-role" | jq -c .

echo "4. switch to workspace_owner"
OW=$(j -H "authorization: Bearer $PA" -d "{\"role\":\"workspace_owner\",\"workspace_id\":\"$WS\",\"label\":\"x\"}" "$API/auth/switch-role" | jq -r .access_token)
A=(-H "authorization: Bearer $OW")
j "${A[@]}" "$API/auth/me" | jq -c '{role, ws: .workspace_id, perms: (.permissions|length)}'
echo "   owner cannot use platform admin API:"; j "${A[@]}" "$API/admin/users" | jq -c .

echo "5. team / project / milestone / label"
TEAM=$(j "${A[@]}" "$API/workspaces/$WS/teams" | jq -r '.[0].id')
j "${A[@]}" "$API/teams/$TEAM" | jq -c '{key, estimate_type, estimate_options}'
PROJ=$(j "${A[@]}" -d '{"name":"Smoke project","status":"in_progress"}' "$API/teams/$TEAM/projects" | jq -r .id)
MS=$(j "${A[@]}" -d '{"name":"M1 Alpha","target_date":"2027-01-31"}' "$API/projects/$PROJ/milestones" | jq -r .id)
LB=$(j "${A[@]}" -d '{"name":"backend","color":"#2563eb"}' "$API/workspaces/$WS/labels" | jq -r .id)
ok "project $PROJ milestone $MS label $LB"

echo "6. issue (fixed status, Linear estimate + priority)"
ISSUE=$(j "${A[@]}" -d "{\"project_id\":\"$PROJ\",\"title\":\"Login page\",\"description\":\"JWT login with role picker\",\"priority\":2,\"estimate\":3,\"milestone_id\":\"$MS\",\"label_ids\":[\"$LB\"]}" "$API/issues")
echo "$ISSUE" | jq -c '{identifier, status, priority, estimate, labels: [.labels[].name]}'
IID=$(echo "$ISSUE" | jq -r .id)
echo "   bad estimate is refused:"; j "${A[@]}" -X PATCH -d '{"estimate":4}' "$API/issues/$IID" | jq -c .detail
echo "   bad status is refused:"; j "${A[@]}" -X PATCH -d '{"status":"Todo"}' "$API/issues/$IID" | jq -c '.detail[0].msg'
j "${A[@]}" -X PATCH -d '{"status":"InProgress"}' "$API/issues/$IID" | jq -c '{status}'

echo "7. tasks (1 issue - many tasks)"
for t in "Form UI" "Token API" "Role picker"; do j "${A[@]}" -d "{\"title\":\"$t\",\"estimate\":1}" "$API/issues/$IID/tasks" >/dev/null; done
T1=$(j "${A[@]}" "$API/issues/$IID/tasks" | jq -r '.[0].id')
j "${A[@]}" -X PATCH -d '{"status":"Done"}' "$API/tasks/$T1" >/dev/null
j "${A[@]}" "$API/issues/$IID" | jq -c '{task_count, task_done}'

echo "8. comment + attachment (MinIO)"
j "${A[@]}" -d '{"body":"Please also add logout"}' "$API/issues/$IID/comments" | jq -c '{body}'
printf 'hello minio' > /tmp/doublea-smoke.txt
curl -sS "${A[@]}" -F "file=@/tmp/doublea-smoke.txt;type=text/plain" "$API/issues/$IID/attachments" | jq -c '{filename, size}'
rm -f /tmp/doublea-smoke.txt

echo "9. saved view"
VID=$(j "${A[@]}" -d "{\"name\":\"High priority\",\"filters\":{\"priority\":[1,2]},\"shared\":true}" "$API/workspaces/$WS/views" | jq -r .id)
j "${A[@]}" "$API/views/$VID/issues" | jq -c '[.[].identifier]'
j "${A[@]}" "$API/projects/$PROJ" | jq -c '{name, progress, milestones: [.milestones[].name]}'

echo "10. context graph (Neo4j via context-svc)"; sleep 1
j "${A[@]}" "$API/issues/$IID/graph" | jq -c '{nodes: [.nodes[].label] , edges: [.edges[].rel]}'

echo "11. agentic API"
j "${A[@]}" "$API/agentic/agents" | jq -c 'if type=="array" then [.[].key] else . end'

echo "12. logout revokes token"
j "${A[@]}" -X POST "$API/auth/logout" -o /dev/null -w '  logout %{http_code}\n'
j "${A[@]}" "$API/auth/me" | jq -c .
