#!/bin/bash
set -e
export ZONE="us-central1-a"
export VM_NAME="tribev2-gpu"

echo "Creating budget alert..."
gcloud billing budgets create \
  --billing-account=$(gcloud billing accounts list --format="value(name)") \
  --display-name="tribev2-cap" \
  --budget-amount=10USD \
  --threshold-rule=percent=50 \
  --threshold-rule=percent=90 \
  --threshold-rule=percent=100 \
  --all-updates-rule=email-notifications-default 2>/dev/null || echo "Budget alert may already exist"

echo "Creating preemptible T4 VM with Ubuntu 22.04..."
gcloud compute instances create $VM_NAME \
  --zone=$ZONE \
  --image-family=ubuntu-2204-lts \
  --image-project=ubuntu-os-cloud \
  --machine-type=n1-standard-4 \
  --accelerator="type=nvidia-tesla-t4,count=1" \
  --metadata="install-nvidia-driver=True" \
  --preemptible \
  --boot-disk-size=100GB \
  --scopes=cloud-platform

echo "✅ VM created: $VM_NAME"
echo "Next: Run install_tribe.sh to install PyTorch and TribeV2"
