# TRIBE Scoring on GCP — Setup + Usage

VM-based scoring. Cheaper than Cloud Run for our infrequent usage (5-15 scores/week)
because the disk-only stopped-VM cost is ~$0.01/hr, and you only pay GPU-rate when running.

**Cost:** ~$0.35/hr running, ~$10/month stopped (100GB disk). At 1 hr/week of scoring,
total is ~$11/month — your $300 trial covers ~27 months.

## Prerequisites

```bash
# 1. Install gcloud CLI (one time, on your laptop)
brew install --cask google-cloud-sdk

# 2. Authenticate (one time, opens browser)
gcloud auth login
gcloud auth application-default login

# 3. Set your project
gcloud config set project noted-function-453615-h6

# 4. Make scripts executable
chmod +x layer3_5/gcp/setup_vm.sh
chmod +x layer3_5/gcp/install_tribe.sh
chmod +x layer3_5/gcp/score_video.sh
```

## Setup (run twice, once each)

```bash
# Creates the VM (T4 GPU) and a $50 budget alert. ~3 min.
layer3_5/gcp/setup_vm.sh

# Installs TRIBE on the VM and pre-fetches the 1GB checkpoint.
# Starts VM, runs install, stops VM. ~5-10 min.
layer3_5/gcp/install_tribe.sh
```

After this the VM is created but **stopped** (saving credits).

## Per-video scoring

```bash
layer3_5/gcp/score_video.sh data/test_clips/ang-acne-stubborn-bumps.mp4
```

What this does:
1. Starts the VM (~30s)
2. Uploads your mp4
3. Runs TRIBE inference on T4 (~1-2 min)
4. Downloads `preds.npy` + `metadata.json` to `data/tribe_predictions/<stem>/`
5. **Auto-stops the VM** (even if anything errors)

Total: ~3-5 min per video round trip. Cost per call: ~$0.03.

## Build the 7-dim profile locally

```bash
/Users/diyasaraf/tribev2/venv/bin/python3 layer3_5/build_profile_from_preds.py \
    --preds data/tribe_predictions/ang-acne-stubborn-bumps/preds.npy \
    --out data/tribe_predictions/ang-acne-stubborn-bumps/profile.json
```

Reads the downloaded preds + your local ROI mask, builds the 7-dim diagnostic
profile (attention / emotion / memory / fluency / intent / context / pre-reflexive)
plus diagnostic flags for low-scoring dimensions.

## Sanity checks

```bash
# Is the VM running right now?
gcloud compute instances describe tribev2-gpu --zone=us-central1-a \
    --format='value(status)'   # should say RUNNING or TERMINATED

# Stop it manually if you forgot
gcloud compute instances stop tribev2-gpu --zone=us-central1-a

# Check current month's spend
gcloud billing accounts list
# (then visit GCP console → Billing → Reports for charts)
```

## Tearing it all down

```bash
gcloud compute instances delete tribev2-gpu --zone=us-central1-a --quiet
```

This deletes the VM + its disk. After that you stop being charged for storage too.
