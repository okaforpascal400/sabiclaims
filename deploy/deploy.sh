#!/usr/bin/env bash
# Deploys UnderCover's backend and agent to Cloud Run, as docs/PLAN_CLOUD_RUN.md
# says: builds the images on Cloud Build from a clean checkout, then deploys the
# agent, with the handlers' Copilot and the context layer as its sidecars, the demo's
# Copilot, with a context layer of its own, and the backend, each from its service file
# with every ${...} filled in. It creates the Artifact Registry repository, the demo's
# queue and the service accounts if they're missing, but never a secret: each secret a
# service file names must already be in Secret Manager.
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
DEMO_COPILOT=undercover-demo-copilot
DEMO_QUEUE=undercover-demo-queue
AGENT_SERVICE=deploy/agent-service.yaml
DEMO_COPILOT_SERVICE=deploy/demo-copilot-service.yaml
BACKEND_SERVICE=deploy/backend-service.yaml
FILLED_IN=(REGION BACKEND AGENT BACKEND_ACCOUNT AGENT_ACCOUNT BACKEND_IMAGE AGENT_IMAGE
  CONTEXT_IMAGE BACKEND_URL AGENT_URL VITE_SUPABASE_URL DEMO_COPILOT DEMO_COPILOT_ACCOUNT
  DEMO_COPILOT_URL DEMO_QUEUE_NAME DEMO_QUEUE_ACCOUNT AGENT_FULL_NAME)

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

# The secrets the service files given name, one per line.
secrets_of() {
  awk '/secretKeyRef:/ { getline; print $2 }' "$@"
}

check_inputs() {
  [[ -z $(git status --porcelain) ]] || fail "commit or stash your changes first: the images are tagged with the commit"
  [[ -n $(gcloud services list --enabled --project="$PROJECT" \
    --filter=config.name=cloudtasks.googleapis.com --format="value(config.name)") ]] \
    || fail "the Cloud Tasks API is off: gcloud services enable cloudtasks.googleapis.com --project=$PROJECT"
  local secret
  for secret in $(secrets_of "$AGENT_SERVICE" "$DEMO_COPILOT_SERVICE" "$BACKEND_SERVICE" | sort -u); do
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

# Make an account if it's missing.
ensure_account() {
  local name=$1
  gcloud iam service-accounts describe "$name@$PROJECT.iam.gserviceaccount.com" --project="$PROJECT" >/dev/null 2>&1 \
    || gcloud iam service-accounts create "$name" --project="$PROJECT" --display-name="$name" >&2
}

# Make a service's account if it's missing, and let it read the secrets its
# service file names.
ensure_service_account() {
  local name=$1 service=$2
  local account="$name@$PROJECT.iam.gserviceaccount.com" secret
  ensure_account "$name"
  for secret in $(secrets_of "$service"); do
    gcloud secrets add-iam-policy-binding "$secret" --project="$PROJECT" \
      --member="serviceAccount:$account" --role=roles/secretmanager.secretAccessor >/dev/null
  done
}

# Make the queue that calls the demo's Copilot if it's missing: 2 turns at once, and a
# few tries, since a turn is only ever worked once. The backend may put turns on it and
# have it call as the queue's own account, which can do nothing but that.
ensure_queue() {
  local member="serviceAccount:$BACKEND_ACCOUNT"
  ensure_account "$DEMO_QUEUE"
  gcloud tasks queues describe "$DEMO_QUEUE" --project="$PROJECT" --location="$REGION" >/dev/null 2>&1 \
    || gcloud tasks queues create "$DEMO_QUEUE" --project="$PROJECT" --location="$REGION" \
      --max-concurrent-dispatches=2 --max-attempts=3 --min-backoff=5s
  gcloud tasks queues add-iam-policy-binding "$DEMO_QUEUE" --project="$PROJECT" --location="$REGION" \
    --member="$member" --role=roles/cloudtasks.enqueuer >/dev/null
  gcloud iam service-accounts add-iam-policy-binding "$DEMO_QUEUE_ACCOUNT" --project="$PROJECT" \
    --member="$member" --role=roles/iam.serviceAccountUser >/dev/null
}

build_images() {
  gcloud builds submit --project="$PROJECT" --region="$REGION" --config=deploy/cloudbuild.yaml \
    --substitutions="_REGION=$REGION,_REPOSITORY=$REPOSITORY,_TAG=$TAG" .
}

# Fill in every ${...} of a service file, deploy it, and let its caller reach it.
# Anyone may reach the backend, which checks sign-ins and keys itself, and the agent,
# which checks the app's key in the same Authorization header Cloud Run's own sign-in
# would use. Only the queue's account may reach the demo's Copilot.
deploy_service() {
  local file=$1 caller=$2 filled name script=()
  filled=$(mktemp)
  for name in "${FILLED_IN[@]}"; do
    script+=(-e "s|\${$name}|${!name}|g")
  done
  sed "${script[@]}" "$file" >"$filled"
  gcloud run services replace "$filled" --project="$PROJECT" --region="$REGION"
  name=$(awk '/^  name:/ { print $2; exit }' "$filled")
  gcloud run services add-iam-policy-binding "$name" --project="$PROJECT" --region="$REGION" \
    --member="$caller" --role=roles/run.invoker >/dev/null
}

# Let the backend read the agent's service, and only that one, to know whether the
# Copilot is on. The role changes nothing and calls nothing.
let_the_backend_read_the_agent() {
  gcloud run services add-iam-policy-binding "$AGENT" --project="$PROJECT" --region="$REGION" \
    --member="serviceAccount:$BACKEND_ACCOUNT" --role=roles/run.viewer >/dev/null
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
AGENT_FULL_NAME="projects/$PROJECT/locations/$REGION/services/$AGENT"
AGENT_ACCOUNT="$AGENT@$PROJECT.iam.gserviceaccount.com"
DEMO_COPILOT_URL="https://$DEMO_COPILOT-$NUMBER.$REGION.run.app"
DEMO_COPILOT_ACCOUNT="$DEMO_COPILOT@$PROJECT.iam.gserviceaccount.com"
DEMO_QUEUE_NAME="projects/$PROJECT/locations/$REGION/queues/$DEMO_QUEUE"
DEMO_QUEUE_ACCOUNT="$DEMO_QUEUE@$PROJECT.iam.gserviceaccount.com"

TEMP=$(mktemp -d)
trap 'rm -rf "$TEMP"' EXIT
export TMPDIR=$TEMP

ensure_repository
ensure_service_account "$AGENT" "$AGENT_SERVICE"
ensure_service_account "$DEMO_COPILOT" "$DEMO_COPILOT_SERVICE"
ensure_service_account "$BACKEND" "$BACKEND_SERVICE"
ensure_queue
build_images
deploy_service "$AGENT_SERVICE" allUsers
let_the_backend_read_the_agent
deploy_service "$DEMO_COPILOT_SERVICE" "serviceAccount:$DEMO_QUEUE_ACCOUNT"
deploy_service "$BACKEND_SERVICE" allUsers
echo "The backend:        $BACKEND_URL"
echo "The agent:          $AGENT_URL"
echo "The demo's Copilot: $DEMO_COPILOT_URL"
