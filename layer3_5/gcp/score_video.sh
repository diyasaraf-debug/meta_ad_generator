#!/bin/bash
# Per-video scoring round trip:
#   1. Start VM
#   2. Upload mp4 via gcloud scp
#   3. Run TRIBE inference, save preds.npy on the VM
#   4. Download preds.npy + metadata.json
#   5. Stop VM (auto, even on error)
#
# Output goes to data/tribe_predictions/<video_stem>/
# Then run build_profile() locally on the downloaded preds.
#
# Usage: layer3_5/gcp/score_video.sh data/test_clips/ang-acne-stubborn-bumps.mp4

set -euo pipefail

PROJECT_ID="noted-function-453615-h6"
ZONE="us-central1-a"
INSTANCE_NAME="tribev2-gpu"

if [ $# -lt 1 ]; then
  echo "Usage: $0 <path/to/video.mp4>"
  exit 1
fi

VIDEO_PATH="$1"
if [ ! -f "$VIDEO_PATH" ]; then
  echo "Video not found: $VIDEO_PATH"
  exit 1
fi

VIDEO_STEM=$(basename "$VIDEO_PATH" .mp4)
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
OUT_DIR="$ROOT/data/tribe_predictions/$VIDEO_STEM"
mkdir -p "$OUT_DIR"

# Always stop the VM on exit, even on error
cleanup() {
  echo "Stopping VM (saves credits) ..."
  gcloud compute instances stop "$INSTANCE_NAME" --zone="$ZONE" --quiet 2>/dev/null || true
}
trap cleanup EXIT

echo "Starting VM ..."
gcloud compute instances start "$INSTANCE_NAME" --zone="$ZONE" --quiet
sleep 25  # wait for SSH

echo "Uploading $VIDEO_PATH ..."
gcloud compute scp "$VIDEO_PATH" "$INSTANCE_NAME":~/tribev2/input.mp4 --zone="$ZONE" --quiet

echo "Running TRIBE inference on T4 ..."
gcloud compute ssh "$INSTANCE_NAME" --zone="$ZONE" --command="$(cat <<'REMOTE'
set -euo pipefail
cd ~/tribev2
source venv/bin/activate
python3 - <<'PY'
import json
import numpy as np
import torch
from tribev2 import TribeModel

print(f'CUDA: {torch.cuda.is_available()}, device: {torch.cuda.get_device_name(0)}')
m = TribeModel.from_pretrained('facebook/tribev2', cache_folder='./cache')
events = m.get_events_dataframe(video_path='input.mp4')
preds, _ = m.predict(events=events, verbose=True)
print(f'preds.shape = {preds.shape}')
np.save('preds.npy', preds)
json.dump({'shape': list(preds.shape), 'dtype': str(preds.dtype),
           'tr_seconds': 1.0, 'n_vertices': int(preds.shape[1])},
          open('metadata.json', 'w'), indent=2)
print('Saved preds.npy + metadata.json')
PY
REMOTE
)"

echo "Downloading preds.npy + metadata.json to $OUT_DIR ..."
gcloud compute scp "$INSTANCE_NAME":~/tribev2/preds.npy "$OUT_DIR/preds.npy" --zone="$ZONE" --quiet
gcloud compute scp "$INSTANCE_NAME":~/tribev2/metadata.json "$OUT_DIR/metadata.json" --zone="$ZONE" --quiet

echo
echo "✅ Done. Outputs in $OUT_DIR"
ls -la "$OUT_DIR"
echo
echo "Next: build the 7-dim profile locally:"
echo "    /Users/diyasaraf/tribev2/venv/bin/python3 layer3_5/build_profile_from_preds.py \\"
echo "        --preds $OUT_DIR/preds.npy \\"
echo "        --out $OUT_DIR/profile.json"
