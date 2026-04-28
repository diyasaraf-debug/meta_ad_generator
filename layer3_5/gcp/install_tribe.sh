#!/bin/bash
# One-time TRIBE install on the GPU VM.
# Starts the VM, SSHes in, installs TRIBE + deps, downloads model weights,
# then stops the VM. Run once.
set -euo pipefail

PROJECT_ID="noted-function-453615-h6"
ZONE="us-central1-a"
INSTANCE_NAME="tribev2-gpu"

echo "Starting VM ..."
gcloud compute instances start "$INSTANCE_NAME" --zone="$ZONE" --quiet

echo "Waiting 30s for boot ..."
sleep 30

REMOTE_INSTALL=$(cat <<'REMOTE'
set -euo pipefail
cd ~

# 1. Clone TRIBE repo
if [ ! -d ~/tribev2 ]; then
  git clone https://github.com/facebookresearch/tribev2.git
fi
cd ~/tribev2

# 2. Create python venv with PyTorch 2.6 (deep-learning image already has torch+CUDA installed,
#    but we use a venv for clean dep isolation)
if [ ! -d venv ]; then
  python3 -m venv venv
fi
source venv/bin/activate

# 3. Install TRIBE
pip install --upgrade pip --quiet
pip install -e . --quiet

# 4. Pre-fetch the ~1GB checkpoint so cold-start is faster on subsequent runs
python3 -c "
from tribev2 import TribeModel
import torch
print(f'CUDA: {torch.cuda.is_available()}, device: {torch.cuda.get_device_name(0) if torch.cuda.is_available() else \"none\"}')
print('Pre-loading TRIBE checkpoint ...')
m = TribeModel.from_pretrained('facebook/tribev2', cache_folder='./cache')
print('Cached.')
"
echo "Install + cache complete."
REMOTE
)

echo "Running install on VM ..."
gcloud compute ssh "$INSTANCE_NAME" --zone="$ZONE" --command="$REMOTE_INSTALL"

echo "Stopping VM (saves credits) ..."
gcloud compute instances stop "$INSTANCE_NAME" --zone="$ZONE" --quiet

echo "✅ TRIBE installed + checkpoint cached on $INSTANCE_NAME"
echo "Next: score a video via layer3_5/gcp/score_video.sh <path/to/video.mp4>"
