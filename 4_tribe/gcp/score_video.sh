#!/bin/bash
# Score one video via TRIBE on the GCP T4 VM.
# Usage: 4_tribe/gcp/score_video.sh <path/to/video.mp4>

set -euo pipefail

PROJECT_ID="noted-function-453615-h6"
ZONE="us-central1-a"
VM="tribev2-gpu"
LOCAL_PY="/Users/diyasaraf/tribev2/venv/bin/python3"
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"

if [ $# -lt 1 ] || [ ! -f "$1" ]; then
  echo "Usage: $0 <path/to/video.mp4>"; exit 1
fi
VIDEO="$1"
STEM=$(basename "$VIDEO" .mp4)
OUT_DIR="$ROOT/data/tribe_predictions/$STEM"
mkdir -p "$OUT_DIR"

cleanup() {
  echo "Stopping VM ..."
  gcloud compute instances stop "$VM" --zone="$ZONE" --project="$PROJECT_ID" --quiet 2>/dev/null || true
}
trap cleanup EXIT

wait_ssh() {
  echo "Waiting for SSH ..."
  until gcloud compute ssh "$VM" --zone="$ZONE" --project="$PROJECT_ID" \
        --command='echo ready' --quiet >/dev/null 2>&1; do
    sleep 5
  done
}

run_remote() {
  gcloud compute ssh "$VM" --zone="$ZONE" --project="$PROJECT_ID" --command="$1"
}

echo "Starting VM ..."
gcloud compute instances start "$VM" --zone="$ZONE" --project="$PROJECT_ID" --quiet
wait_ssh

# ── Ensure NVIDIA driver active ──────────────────────────────────────────────
if ! run_remote 'nvidia-smi >/dev/null 2>&1'; then
  echo "NVIDIA driver missing — installing (will reboot) ..."
  run_remote '
set -e
sudo apt-get update -qq
sudo apt-get install -y -qq build-essential dkms python3 curl
curl -fsSL https://raw.githubusercontent.com/GoogleCloudPlatform/compute-gpu-installation/main/linux/install_gpu_driver.py -o /tmp/install_gpu_driver.py
sudo python3 /tmp/install_gpu_driver.py
sudo reboot
' || true   # reboot kills the SSH connection — expected
  echo "Waiting for VM to come back from reboot ..."
  sleep 30
  wait_ssh
  if ! run_remote 'nvidia-smi >/dev/null 2>&1'; then
    echo "ERROR: driver still not active after install. Check 'gcloud compute ssh $VM --command nvidia-smi'"; exit 2
  fi
  echo "Driver active."
fi

# ── Upload video ─────────────────────────────────────────────────────────────
echo "Uploading $VIDEO ..."
gcloud compute scp "$VIDEO" "$VM":~/input.mp4 \
  --zone="$ZONE" --project="$PROJECT_ID" --quiet

# ── Run inference ────────────────────────────────────────────────────────────
echo "Running TRIBE inference ..."
run_remote '
set -euo pipefail
source ~/tribe-env/bin/activate
cd ~/tribev2
python3 - <<PY
import json, numpy as np, torch
from tribev2 import TribeModel
assert torch.cuda.is_available(), "CUDA not available on VM"
print(f"GPU: {torch.cuda.get_device_name(0)}")
m = TribeModel.from_pretrained("facebook/tribev2", cache_folder="./cache")
events = m.get_events_dataframe(video_path="/home/'"$(whoami)"'/input.mp4")
preds, _ = m.predict(events=events, verbose=True)
print(f"preds.shape = {preds.shape}")
np.save("/tmp/preds.npy", preds)
json.dump({"shape": list(preds.shape), "dtype": str(preds.dtype),
           "tr_seconds": 1.0, "n_vertices": int(preds.shape[1])},
          open("/tmp/metadata.json","w"))
PY
'

# ── Download ─────────────────────────────────────────────────────────────────
echo "Downloading preds.npy + metadata.json ..."
gcloud compute scp "$VM":/tmp/preds.npy     "$OUT_DIR/preds.npy" \
  --zone="$ZONE" --project="$PROJECT_ID" --quiet
gcloud compute scp "$VM":/tmp/metadata.json "$OUT_DIR/metadata.json" \
  --zone="$ZONE" --project="$PROJECT_ID" --quiet

# ── Build 7-dim profile locally ──────────────────────────────────────────────
echo "Building profile locally ..."
"$LOCAL_PY" "$ROOT/4_tribe/build_profile_from_preds.py" \
  --preds "$OUT_DIR/preds.npy" \
  --out   "$OUT_DIR/profile.json"

echo
echo "Done. Outputs in $OUT_DIR"
ls -la "$OUT_DIR"
