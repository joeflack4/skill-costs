#!/usr/bin/env bash
# Builds and deploys the dashboard to Cloud Run. GitHub Actions runs this; it also works from a computer signed in to gcloud.
# Needs PROJECT_ID, REGION, RUNTIME_SA and BUILDER_SA (`terraform output` shows them).
set -euo pipefail
cd "$(dirname "$0")/.."
gcloud run deploy skill-costs --source . --quiet \
  --project "${PROJECT_ID:?}" --region "${REGION:?}" \
  --build-service-account "projects/$PROJECT_ID/serviceAccounts/${BUILDER_SA:?}" --service-account "${RUNTIME_SA:?}" \
  --no-invoker-iam-check --min-instances 0 --max-instances 1 --concurrency 40 --cpu 1 --memory 512Mi \
  --set-secrets "DATABASE_URL=skill-costs-database-url:latest,DASHBOARD_PASSWORD_HASH=skill-costs-password-hash:latest,SESSION_KEY=skill-costs-session-key:latest"
