#!/usr/bin/env bash
# Preview-only deployment. Explicit inputs; never enables production writes or a scheduler.
set -euo pipefail
: "${PROJECT_ID:?Existing Google Cloud project ID required}"
: "${REGION:?Cloud Run region required}"
: "${ARTIFACT_REPO:?Existing Docker Artifact Registry repo required}"
: "${RUNTIME_SA:?Existing dedicated runtime service account email required}"
: "${FIREBASE_SECRET:?Existing Secret Manager secret name required}"
: "${SECRET_VERSION:?Existing explicit secret version required}"
: "${GCAL_ID:?Existing authorized calendar ID required}"
: "${CONFIRM_PREVIEW:?Set CONFIRM_PREVIEW=YES after verifying costs and IAM}"
[[ "$CONFIRM_PREVIEW" == YES ]] || exit 1
[[ "$SECRET_VERSION" =~ ^[0-9]+$ ]] || { echo "Use an explicit numeric secret version"; exit 1; }
root="$(cd "$(dirname "$0")/../.." && pwd)"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
mkdir -p "$work/scripts"
cp "$root/cloud/gcal/Dockerfile" "$work/Dockerfile"
cp "$root/scripts/sync_gcal.py" "$root/scripts/run_gcal_locked.py" "$work/scripts/"
tag="$(date -u +%Y%m%d%H%M%S)"
image="$REGION-docker.pkg.dev/$PROJECT_ID/$ARTIFACT_REPO/guo-gcal-sync:$tag"
job=guo-gcal-sync-preview
gcloud artifacts repositories describe "$ARTIFACT_REPO" --location="$REGION" --project="$PROJECT_ID" >/dev/null
gcloud secrets versions describe "$SECRET_VERSION" --secret="$FIREBASE_SECRET" --project="$PROJECT_ID" >/dev/null
gcloud builds submit "$work" --project="$PROJECT_ID" --tag="$image"
gcloud run jobs create "$job" --project="$PROJECT_ID" --region="$REGION" \
  --image="$image" --service-account="$RUNTIME_SA" \
  --tasks=1 --parallelism=1 --task-timeout=8m --max-retries=0 \
  --cpu=1 --memory=512Mi \
  --set-env-vars="GCAL_ID=$GCAL_ID,GCAL_DRY_RUN=true,GCAL_ALLOW_DELETE=false" \
  --set-secrets="FIREBASE_SA_JSON=$FIREBASE_SECRET:$SECRET_VERSION"
gcloud run jobs execute "$job" --project="$PROJECT_ID" --region="$REGION" --wait
echo "Preview job completed. Inspect logs before planning a production cutover."
echo "No Scheduler was created; no live calendar writes were enabled."
