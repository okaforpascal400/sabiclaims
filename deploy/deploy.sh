#!/usr/bin/env bash
# Deploys UnderCover's backend and agent to Cloud Run, as docs/PLAN_CLOUD_RUN.md
# says: builds the images on Cloud Build from a clean checkout, then deploys the
# agent, with the context layer as its sidecar, and the backend, each from its
# service file with every ${...} filled in. It creates the Artifact Registry
# repository and the two service accounts if they're missing, but never a secret:
# each secret a service file names must already be in Secret Manager.
#
# It deploys only with the live Supabase project's address, never the laptop's:
#
#   VITE_SUPABASE_URL=https://ibdiyycdremyzmepbbcx.supabase.co bash deploy/deploy.sh
set -euo pipefail
shopt -s inherit_errexit
cd "$(dirname "$0")/.."

PROJECT=undercover-live-pascal
CONFIGURATION=undercover
REGION=europe-west3
LIVE_SUPABASE_URL=https://ibdiyycdremyzmepbbcx.supabase.co
REPOSITORY=undercover
BACKEND=undercover-backend
AGENT=undercover-agent
SERVICES=(deploy/agent-service.yaml deploy/backend-service.yaml)
FILLED_IN=(REGION BACKEND AGENT BACKEND_ACCOUNT AGENT_ACCOUNT BACKEND_IMAGE AGENT_IMAGE
  CONTEXT_IMAGE BACKEND_URL AGENT_URL VITE_SUPABASE_URL)

fail() {
  echo "deploy: $*" >&2
  exit 1
}

check_supabase() {
  [[ -n ${VITE_SUPABASE_URL:-} ]] || fail "set VITE_SUPABASE_URL, the Supabase project's address"
  [[ $VITE_SUPABASE_URL == "$LIVE_SUPABASE_URL" ]] \
    || fail "VITE_SUPABASE_URL is '$VITE_SUPABASE_URL', not the live project's, '$LIVE_SUPABASE_URL'"
}

check_gcloud() {
  local active project
  active=$(gcloud config configurations list --filter=is_active:true --format="value(name)")
  project=$(gcloud config get-value project 2>/dev/null)
  [[ $active == "$CONFIGURATION" ]] || fail "the active gcloud configuration is '$active', not '$CONFIGURATION'"
  [[ $project == "$PROJECT" ]] || fail "the active project is '$project', not '$PROJECT'"
}

# The secrets a service file names, one per line.
secrets_of() {
  awk '/secretKeyRef:/ { getline; print $2 }' "$1"
}

check_inputs() {
  [[ -z $(git status --porcelain) ]] || fail "commit or stash your changes first: the images are tagged with the commit"
  local secret
  for secret in $(secrets_of "${SERVICES[0]}"; secrets_of "${SERVICES[1]}"); do
    [[ -n $(gcloud secrets versions list "$secret" --project="$PROJECT" \
      --filter=state:enabled --limit=1 --format="value(name)" 2>/dev/null) ]] \
      || fail "secret $secret isn't in Secret Manager with an enabled version"
  done
}

ensure_repository() {
  gcloud artifacts repositories describe "$REPOSITORY" --project="$PROJECT" --location="$REGION" >/dev/null 2>&1 \
    || gcloud artifacts repositories create "$REPOSITORY" --project="$PROJECT" --location="$REGION" \
      --repository-format=docker --description="UnderCover's images"
}

# Make a service's account if it's missing, and let it read the secrets its
# service file names.
ensure_account() {
  local name=$1 service=$2
  local account="$name@$PROJECT.iam.gserviceaccount.com" secret
  gcloud iam service-accounts describe "$account" --project="$PROJECT" >/dev/null 2>&1 \
    || gcloud iam service-accounts create "$name" --project="$PROJECT" --display-name="$name" >&2
  for secret in $(secrets_of "$service"); do
    gcloud secrets add-iam-policy-binding "$secret" --project="$PROJECT" \
      --member="serviceAccount:$account" --role=roles/secretmanager.secretAccessor >/dev/null
  done
}

build_images() {
  gcloud builds submit --project="$PROJECT" --region="$REGION" --config=deploy/cloudbuild.yaml \
    --substitutions="_REGION=$REGION,_REPOSITORY=$REPOSITORY,_TAG=$TAG" .
}

# Fill in every ${...} of a service file, deploy it, and let anyone reach it: the
# backend checks sign-ins and keys itself, and the agent checks the app's key in
# the same Authorization header Cloud Run's own sign-in would use.
deploy_service() {
  local file=$1 filled name script=()
  filled=$(mktemp)
  for name in "${FILLED_IN[@]}"; do
    script+=(-e "s|\${$name}|${!name}|g")
  done
  sed "${script[@]}" "$file" >"$filled"
  gcloud run services replace "$filled" --project="$PROJECT" --region="$REGION"
  name=$(awk '/^  name:/ { print $2; exit }' "$filled")
  gcloud run services add-iam-policy-binding "$name" --project="$PROJECT" --region="$REGION" \
    --member=allUsers --role=roles/run.invoker >/dev/null
}

check_supabase
check_gcloud
check_inputs
TAG=$(git rev-parse --short HEAD)
NUMBER=$(gcloud projects describe "$PROJECT" --format="value(projectNumber)")
IMAGES="$REGION-docker.pkg.dev/$PROJECT/$REPOSITORY"
BACKEND_IMAGE="$IMAGES/backend:$TAG"
AGENT_IMAGE="$IMAGES/agent:$TAG"
CONTEXT_IMAGE="$IMAGES/context:$TAG"
BACKEND_URL="https://$BACKEND-$NUMBER.$REGION.run.app"
AGENT_URL="https://$AGENT-$NUMBER.$REGION.run.app"
BACKEND_ACCOUNT="$BACKEND@$PROJECT.iam.gserviceaccount.com"
AGENT_ACCOUNT="$AGENT@$PROJECT.iam.gserviceaccount.com"

TEMP=$(mktemp -d)
trap 'rm -rf "$TEMP"' EXIT
export TMPDIR=$TEMP

ensure_repository
ensure_account "$AGENT" "${SERVICES[0]}"
ensure_account "$BACKEND" "${SERVICES[1]}"
build_images
deploy_service "${SERVICES[0]}"
deploy_service "${SERVICES[1]}"
echo "The backend: $BACKEND_URL"
echo "The agent:   $AGENT_URL"
