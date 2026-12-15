#!/usr/bin/env bash
# Renders the knowledge-base template (default + second variant with another domain and ontology namespace)
# and runs the generated repo's gates (`just check`: ruff format/lint, mypy strict, deptry, ontology lint,
# OpenAPI, unit + architecture + integration tests against PostgreSQL 18 + pgvector + Apache AGE including
# the retrieval/extraction eval thresholds, coverage, contract drift). The first variant also gets the
# container checks (hadolint, image build, smoke test), the Kubernetes manifest check (kustomize +
# kubeconform) and workflow lint (actionlint, zizmor).
# Used locally and in this repo's CI (.github/workflows/template.yml). Needs Docker, uv, just, copier.
#
# Usage: ci/test-template.sh [out_dir]
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"  # template repo root
OUT="${1:-$ROOT/.template-test}"
TEMPLATE="$ROOT"
HADOLINT_IMAGE="hadolint/hadolint:v2.16.1"

mkdir -p "$OUT"

render() {
  local dir="$1"
  shift
  echo "::group::render $dir"
  rm -rf "${OUT:?}/${dir:?}"
  copier copy --trust --defaults --quiet "$@" "$TEMPLATE" "$OUT/$dir"
  # A git repo: contract drift check (git diff) and workflow linters need one.
  git -C "$OUT/$dir" init -q
  git -C "$OUT/$dir" add -A
  git -C "$OUT/$dir" -c user.name=template-test -c user.email=template-test@example.invalid commit -qm init
  echo "::endgroup::"
}

run_gates() {
  local dir="$1"
  echo "::group::$dir: just check"
  (cd "$OUT/$dir" && uv sync --locked -q && just check)
  echo "::endgroup::"
}

image_smoke() {
  local dir="$1" tag="knowledge-base-template-test:$1" port=18100
  echo "::group::$dir: hadolint + image + smoke test"
  docker run --rm -i "$HADOLINT_IMAGE" <"$OUT/$dir/Dockerfile"
  docker build -q -t "$tag" "$OUT/$dir"
  test "$(docker inspect -f '{{.Config.User}}' "$tag")" = "10001"
  docker rm -f "$dir-smoke" >/dev/null 2>&1 || true
  docker run -d --rm -p "$port:8000" -e DATABASE_URL=postgresql://unused@localhost/unused --name "$dir-smoke" "$tag" >/dev/null
  local ok=1
  for _ in $(seq 1 30); do
    if curl -sf "http://localhost:$port/healthz/live" >/dev/null; then ok=0; break; fi
    sleep 1
  done
  local anonymous
  anonymous="$(curl -s -o /dev/null -w '%{http_code}' -X POST -H 'content-type: application/json' \
    -d '{"query":"x"}' "http://localhost:$port/api/search")"
  docker stop "$dir-smoke" >/dev/null
  [[ $ok -eq 0 ]] || { echo "/healthz/live did not answer"; exit 1; }
  [[ "$anonymous" == "401" ]] || { echo "anonymous /api/search returned $anonymous, expected 401"; exit 1; }
  echo "image ok: /healthz/live 200, anonymous /api/search 401, user 10001"
  echo "::endgroup::"
}

deploy_check() {
  local dir="$1"
  echo "::group::$dir: kustomize build + kubeconform (deploy/overlays/*)"
  (cd "$OUT/$dir" && just deploy-check)
  echo "::endgroup::"
}

workflow_lint() {
  local dir="$1"
  echo "::group::$dir: actionlint + zizmor + shellcheck"
  (cd "$OUT/$dir" &&
    uvx --from actionlint-py actionlint &&
    uvx zizmor --persona pedantic --no-online-audits .github/workflows &&
    uvx --from shellcheck-py shellcheck -x scripts/*.sh .claude/hooks/*.sh)
  echo "::endgroup::"
}

render kb-example
render kb-legal --data project_name=kb-legal --data http_port=5101 \
  --data ontology_namespace=https://example.org/legal/ontology/

run_gates kb-example
run_gates kb-legal
image_smoke kb-example
deploy_check kb-example
workflow_lint kb-example

echo "All knowledge-base variants passed"
