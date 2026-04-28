#!/bin/bash
# One-time setup: create the TRIBE GPU VM on GCP.
# Idempotent — safe to re-run.
set -euo pipefail

# === CONFIG (edit if needed) ===
export PROJECT_ID="noted-function-453615-h6"
export ZONE="us-central1-a"
export INSTANCE_NAME="tribev2-gpu"
export MACHINE_TYPE="n1-standard-4"
export DISK_GB=100
export BUDGET_USD=50

# === Sanity ===
command -v gcloud >/dev/null || {
  echo "gcloud CLI not installed. Run: brew install --cask google-cloud-sdk"
  exit 1
}

echo "Setting active project: $PROJECT_ID"
gcloud config set project "$PROJECT_ID"
gcloud config set compute/zone "$ZONE"

echo "Enabling Compute Engine API (idempotent) ..."
gcloud services enable compute.googleapis.com

# === Create VM ===
if gcloud compute instances describe "$INSTANCE_NAME" --zone="$ZONE" >/dev/null 2>&1; then
  echo "VM $INSTANCE_NAME already exists — skipping creation."
else
  echo "Creating VM $INSTANCE_NAME (T4 GPU, ${DISK_GB}GB disk) ..."
  gcloud compute instances create "$INSTANCE_NAME" \
    --zone="$ZONE" \
    --image-family=pytorch-latest-gpu \
    --image-project=deeplearning-platform-release \
    --machine-type="$MACHINE_TYPE" \
    --maintenance-policy=TERMINATE \
    --accelerator="type=nvidia-tesla-t4,count=1" \
    --metadata="install-nvidia-driver=True" \
    --boot-disk-size="${DISK_GB}GB" \
    --scopes=cloud-platform
fi

# === Budget alert ===
echo
echo "Setting \$${BUDGET_USD} budget alert ..."
BILLING_ACCT=$(gcloud billing accounts list --format="value(name)" --limit=1)
if [ -n "$BILLING_ACCT" ]; then
  gcloud billing budgets create \
    --billing-account="$BILLING_ACCT" \
    --display-name="tribev2-alert" \
    --budget-amount="${BUDGET_USD}USD" \
    --threshold-rule=percent=50 \
    --threshold-rule=percent=90 \
    --threshold-rule=percent=100 \
    --all-updates-rule-monitoring-notification-channels=  \
    2>&1 | grep -v "already exists" || true
else
  echo "  (no billing account found — skipping budget. Set up billing in GCP console first.)"
fi

# === Stop VM immediately to save credits ===
echo
echo "Stopping VM (only billed when running) ..."
gcloud compute instances stop "$INSTANCE_NAME" --zone="$ZONE" --quiet || true

echo
echo "✅ VM created: $INSTANCE_NAME (zone $ZONE, project $PROJECT_ID)"
echo "Next: install TRIBE on it via:"
echo "    layer3_5/gcp/install_tribe.sh"
