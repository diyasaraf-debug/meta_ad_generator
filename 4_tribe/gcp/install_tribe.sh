#!/bin/bash
# Non-interactive TRIBE install on the GCP VM. Idempotent — safe to re-run.
#
# Reads HF token from local .env (HF_TOKEN) and passes via SSH env. Doesn't
# prompt — runs cleanly under `gcloud compute ssh`.
#
# Steps on the VM:
#   1. Install NVIDIA driver (Google's helper script) → reboot if needed
#   2. Install system deps + create ~/tribe-env venv
#   3. Install PyTorch with CUDA 11.8
#   4. Clone facebookresearch/tribev2 into ~/tribev2 (or skip if present)
#   5. Install tribev2 via pip install -e .
#   6. Verify CUDA + import works
#   7. Pre-fetch facebook/tribev2 checkpoint (~1GB) so first scoring is fast
set -euo pipefail

PROJECT_ID="noted-function-453615-h6"
ZONE="us-central1-a"
VM="tribev2-gpu"

# Read HF token from local .env
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
if [ -f "$ROOT/.env" ]; then
  set -a; source "$ROOT/.env"; set +a
fi
HF="${HF_TOKEN:-}"
if [ -z "$HF" ]; then
  echo "WARNING: HF_TOKEN not set in $ROOT/.env. Continuing without — Llama-3.2 gated download may fail."
fi

ssh_cmd() {
  gcloud compute ssh "$VM" --zone="$ZONE" --project="$PROJECT_ID" --quiet --command="$1"
}

wait_ssh() {
  echo "Waiting for SSH ..."
  until gcloud compute ssh "$VM" --zone="$ZONE" --project="$PROJECT_ID" \
        --command='echo ready' --quiet >/dev/null 2>&1; do
    sleep 5
  done
}

echo "Starting VM ..."
gcloud compute instances start "$VM" --zone="$ZONE" --project="$PROJECT_ID" --quiet
wait_ssh

# ── Step 1: NVIDIA driver ────────────────────────────────────────────────────
if ! ssh_cmd 'nvidia-smi >/dev/null 2>&1'; then
  echo "Installing NVIDIA driver (will reboot) ..."
  ssh_cmd '
set -e
# Repair any corrupt apt cache from prior failed runs
sudo rm -rf /var/lib/apt/lists/*
sudo rm -rf /var/cache/apt/archives/partial/*
sudo apt-get clean
sudo apt-get update -qq
sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -qq build-essential dkms python3 curl
curl -fsSL https://raw.githubusercontent.com/GoogleCloudPlatform/compute-gpu-installation/main/linux/install_gpu_driver.py -o /tmp/install_gpu_driver.py
sudo python3 /tmp/install_gpu_driver.py
sudo nohup reboot &
' || true
  echo "Waiting for VM reboot ..."
  sleep 45
  wait_ssh
  if ! ssh_cmd 'nvidia-smi >/dev/null 2>&1'; then
    echo "ERROR: driver still not active. Inspect: gcloud compute ssh $VM --command 'sudo dmesg | tail -50'"
    exit 2
  fi
fi
echo "✅ NVIDIA driver active."
ssh_cmd 'nvidia-smi | head -12'

# ── Step 2-7: full TRIBE install (non-interactive) ───────────────────────────
echo "Installing TRIBE (non-interactive, may take 10-15 min) ..."

# Pass HF token via env in the SSH command
gcloud compute ssh "$VM" --zone="$ZONE" --project="$PROJECT_ID" --quiet \
  --command="HF_TOKEN='$HF' HUGGING_FACE_HUB_TOKEN='$HF' bash -s" <<'REMOTE'
set -euo pipefail

# System deps (clean any corrupt apt cache from prior runs)
sudo rm -rf /var/lib/apt/lists/* /var/cache/apt/archives/partial/* 2>/dev/null || true
sudo apt-get clean
sudo apt-get update -qq
sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -qq software-properties-common git ffmpeg

# Python 3.11 (TRIBE pyproject requires-python = ">=3.11", Ubuntu 22.04 ships 3.10)
if ! command -v python3.11 >/dev/null 2>&1; then
  sudo add-apt-repository -y ppa:deadsnakes/ppa
  sudo apt-get update -qq
  sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -qq \
    python3.11 python3.11-venv python3.11-dev
fi
echo "python3.11: $(python3.11 --version)"

# Venv on Python 3.11 (recreate if existing was 3.10)
PY311_VENV_OK="false"
if [ -x ~/tribe-env/bin/python3.11 ]; then PY311_VENV_OK="true"; fi
if [ "$PY311_VENV_OK" != "true" ]; then
  rm -rf ~/tribe-env
  python3.11 -m venv ~/tribe-env
fi
source ~/tribe-env/bin/activate
python3 --version
pip install --upgrade pip --quiet

# PyTorch with CUDA 11.8 (matches Google's stock driver)
if ! python3 -c 'import torch; assert torch.cuda.is_available()' 2>/dev/null; then
  echo "Installing PyTorch with CUDA 11.8 ..."
  pip install torch torchvision torchaudio --index-url https://download.pytorch.org/whl/cu118 --quiet
fi
python3 -c 'import torch; print(f"torch {torch.__version__}, cuda={torch.cuda.is_available()}")'

# Clone tribev2
if [ ! -d ~/tribev2 ]; then
  git clone https://github.com/facebookresearch/tribev2.git ~/tribev2
fi
cd ~/tribev2

# Install tribev2 (no [plotting] — saves nilearn/pyarrow heaviness, profile is built locally)
pip install -e . --quiet
# uvx is needed by tribev2/eventstransforms.py for whisperx audio→text transcription
pip install uv --quiet
# tribev2 + neuralset want numpy>=2.1; user-edit had <2 which contradicts. Pin to 2.2.6 per pyproject.
pip install 'numpy==2.2.6' --quiet

# HF auth — non-interactive
if [ -n "${HF_TOKEN:-}" ]; then
  pip install huggingface_hub --quiet
  python3 -c "from huggingface_hub import login; login(token='${HF_TOKEN}', add_to_git_credential=False)"
fi

# Pre-fetch checkpoint to verify install works end-to-end
python3 - <<'PY'
import torch
from tribev2 import TribeModel
print(f"torch.cuda.is_available: {torch.cuda.is_available()}")
print(f"GPU: {torch.cuda.get_device_name(0)}")
print("Pre-loading TRIBE checkpoint ...")
m = TribeModel.from_pretrained("facebook/tribev2", cache_folder="./cache")
print("✅ Model loaded — install complete.")
PY
REMOTE

echo
echo "✅ TRIBE install complete on $VM. Stopping VM to save credits ..."
gcloud compute instances stop "$VM" --zone="$ZONE" --project="$PROJECT_ID" --quiet

echo
echo "Next: 4_tribe/gcp/score_video.sh data/test_clips/ang-acne-stubborn-bumps.mp4"
