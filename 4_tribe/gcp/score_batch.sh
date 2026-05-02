#!/bin/bash
# Batch-score multiple videos through TRIBE in one VM session.
#
# Survives SSH disconnects: kicks off inference as a detached `nohup` job on the
# VM, then polls a short-lived SSH connection for /tmp/tribe_done.flag. The
# previous version held one long SSH session open during inference; if the
# connection dropped (e.g. residential network blip), the whole batch died.
#
# Usage:
#   4_tribe/gcp/score_batch.sh <video1.mp4> <video2.mp4> ...

set -euo pipefail

PROJECT_ID="noted-function-453615-h6"
ZONE="us-central1-a"
VM="tribev2-gpu"
LOCAL_PY="/Users/diyasaraf/tribev2/venv/bin/python3"
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
POLL_SECONDS=30
MAX_POLL_MINUTES=120

if [ $# -lt 1 ]; then
  echo "Usage: $0 <video1.mp4> [video2.mp4 ...]"
  exit 1
fi

for v in "$@"; do
  if [ ! -f "$v" ]; then
    echo "Not found: $v"; exit 1
  fi
done

cleanup() {
  echo
  echo "Stopping VM ..."
  gcloud compute instances stop "$VM" --zone="$ZONE" --project="$PROJECT_ID" --quiet 2>/dev/null || true
}
trap cleanup EXIT

ssh_run() {
  gcloud compute ssh "$VM" --zone="$ZONE" --project="$PROJECT_ID" --command="$1" --quiet
}

ssh_run_silent() {
  gcloud compute ssh "$VM" --zone="$ZONE" --project="$PROJECT_ID" --command="$1" --quiet >/dev/null 2>&1
}

wait_ssh() {
  until ssh_run_silent 'echo ready'; do
    sleep 5
  done
}

echo "Starting VM ..."
if ! gcloud compute instances start "$VM" --zone="$ZONE" --project="$PROJECT_ID" --quiet; then
  echo "FATAL: failed to start VM. Check billing on project $PROJECT_ID:"
  echo "  https://console.cloud.google.com/billing/linkedaccount?project=$PROJECT_ID"
  exit 1
fi
wait_ssh

# Clean any prior run state on the VM
ssh_run_silent 'rm -f /tmp/tribe_done.flag /tmp/tribe_run.log /tmp/tribe_run.py /tmp/output_*.npy /tmp/output_*.json ~/input_*.mp4 || true'

echo "Uploading $# videos ..."
i=0
declare -a STEMS
for v in "$@"; do
  i=$((i + 1))
  stem=$(basename "$v" .mp4)
  STEMS+=("$stem")
  echo "  [$i/$#] $stem"
  gcloud compute scp "$v" "$VM:~/input_${i}.mp4" \
    --zone="$ZONE" --project="$PROJECT_ID" --quiet
done

# Stage the inference script as a real file on the VM so nohup can run it
# detached from any SSH session.
LOCAL_RUNNER=$(mktemp -t tribe_run.XXXXXX.py)
cat > "$LOCAL_RUNNER" <<'PY'
import json, time, sys, traceback
from pathlib import Path
import numpy as np
import torch
from tribev2 import TribeModel

DONE_FLAG = Path('/tmp/tribe_done.flag')

try:
    print(f'CUDA: {torch.cuda.is_available()}, GPU: {torch.cuda.get_device_name(0)}')
    print('Loading TRIBE checkpoint (one-time per batch) ...')
    m = TribeModel.from_pretrained('facebook/tribev2', cache_folder='./cache')
    print('Model ready.')

    inputs = sorted(Path('/home/diyasaraf').glob('input_*.mp4'))
    for i, vp in enumerate(inputs):
        stem = vp.stem.replace('input_', 'output_')
        print(f'\n[{i+1}/{len(inputs)}] scoring {vp.name}')
        t0 = time.time()
        try:
            events = m.get_events_dataframe(video_path=str(vp))
            preds, _ = m.predict(events=events, verbose=True)
            np.save(f'/tmp/{stem}.npy', preds)
            meta = {'shape': list(preds.shape), 'dtype': str(preds.dtype),
                    'tr_seconds': 1.0, 'n_vertices': int(preds.shape[1]),
                    'elapsed_sec': round(time.time()-t0, 1)}
            Path(f'/tmp/{stem}.json').write_text(json.dumps(meta, indent=2))
            print(f'  preds shape {preds.shape}, took {time.time()-t0:.1f}s')
        except Exception as e:
            print(f'  FAILED on {vp.name}: {type(e).__name__}: {e}')
            traceback.print_exc()

    DONE_FLAG.write_text('ok\n')
except Exception as e:
    print(f'FATAL: {type(e).__name__}: {e}')
    traceback.print_exc()
    DONE_FLAG.write_text(f'fail: {type(e).__name__}: {e}\n')
PY

gcloud compute scp "$LOCAL_RUNNER" "$VM:/tmp/tribe_run.py" \
  --zone="$ZONE" --project="$PROJECT_ID" --quiet
rm -f "$LOCAL_RUNNER"

echo
echo "Launching detached inference (survives SSH drops) ..."
ssh_run "bash -lc 'cd ~/tribev2 && source ~/tribe-env/bin/activate && nohup python3 /tmp/tribe_run.py > /tmp/tribe_run.log 2>&1 & disown; echo launched pid=\$!'"

echo
echo "Polling for completion (every ${POLL_SECONDS}s, max ${MAX_POLL_MINUTES}min) ..."
deadline=$(( $(date +%s) + MAX_POLL_MINUTES * 60 ))
while :; do
  if [ "$(date +%s)" -gt "$deadline" ]; then
    echo "Timed out after ${MAX_POLL_MINUTES}min. Last 40 lines of remote log:"
    ssh_run 'tail -40 /tmp/tribe_run.log' || true
    exit 1
  fi
  status=$(gcloud compute ssh "$VM" --zone="$ZONE" --project="$PROJECT_ID" \
            --command='if [ -f /tmp/tribe_done.flag ]; then cat /tmp/tribe_done.flag; else echo PENDING; fi' \
            --quiet 2>/dev/null || echo "SSH_BLIP")
  if [ "$status" = "SSH_BLIP" ]; then
    echo "  ssh blip — retrying in ${POLL_SECONDS}s"
  elif [ "$status" = "PENDING" ]; then
    # Tail the last line of the log so progress is visible
    last=$(ssh_run 'tail -1 /tmp/tribe_run.log 2>/dev/null || echo "(no log yet)"' 2>/dev/null || echo "(no log)")
    echo "  $(date +%H:%M:%S)  pending — $last"
  elif [[ "$status" == ok* ]]; then
    echo "  done."
    break
  else
    echo "  remote run reported failure: $status"
    echo "Last 40 lines of remote log:"
    ssh_run 'tail -40 /tmp/tribe_run.log' || true
    exit 1
  fi
  sleep "$POLL_SECONDS"
done

echo
echo "Downloading preds + metadata ..."
i=0
for stem in "${STEMS[@]}"; do
  i=$((i + 1))
  remote_stem="output_${i}"
  out_dir="$ROOT/data/tribe_predictions/${stem}"
  mkdir -p "$out_dir"
  echo "  [$i/$#] $stem"
  gcloud compute scp "$VM:/tmp/${remote_stem}.npy"  "$out_dir/preds.npy"      --zone="$ZONE" --project="$PROJECT_ID" --quiet 2>/dev/null || echo "    (preds.npy missing — likely failed inference)"
  gcloud compute scp "$VM:/tmp/${remote_stem}.json" "$out_dir/metadata.json" --zone="$ZONE" --project="$PROJECT_ID" --quiet 2>/dev/null || true
done

# Pull the run log too — useful when some videos fail
gcloud compute scp "$VM:/tmp/tribe_run.log" "$ROOT/data/tribe_predictions/last_run.log" \
  --zone="$ZONE" --project="$PROJECT_ID" --quiet 2>/dev/null || true

echo
echo "Building 7-dim profiles locally ..."
for stem in "${STEMS[@]}"; do
  out_dir="$ROOT/data/tribe_predictions/${stem}"
  if [ -f "$out_dir/preds.npy" ]; then
    echo "  → $stem"
    "$LOCAL_PY" "$ROOT/4_tribe/build_profile_from_preds.py" \
      --preds "$out_dir/preds.npy" \
      --out   "$out_dir/profile.json" 2>&1 | tail -8
  fi
done

echo
echo "✅ Batch complete. Profiles in data/tribe_predictions/"
