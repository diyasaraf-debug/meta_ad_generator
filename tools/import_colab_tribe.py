"""
Import TRIBE outputs produced manually in Google Colab.

The Colab output is a JSON of the form:
  {
    "model_metadata": {model_name, source_file, n_vertices, n_timesteps, ...},
    "segments": list[T] (event annotations from TRIBE training, not our cohort
                         event log — ignored on import),
    "neural_predictions": list[T] of list[20484] (the BOLD predictions),
    "audio_waveform": [...]   (large; ignored)
  }

This importer:
  1. Reads the JSON
  2. Resolves the library_id from `source_file` ("1171488621550805.mp4" → "1171488621550805")
  3. Writes data/tribe_predictions/<library_id>/preds.npy  (T, 20484) float32
                                                metadata.json
                                                profile.json (built from preds)
  4. Force-rebuilds the cached graph_model for that ad

Usage:
  venv/bin/python3 tools/import_colab_tribe.py tribe_v2_final_output.json
  venv/bin/python3 tools/import_colab_tribe.py tribe_v2_*.json   # multiple
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).parent.parent
TRIBE_DIR = ROOT / "data" / "tribe_predictions"

sys.path.insert(0, str(Path(__file__).parent))


def library_id_from_source(source_file: str) -> str:
    return Path(source_file).stem


def import_one(json_path: Path, force: bool = False) -> str:
    payload = json.loads(json_path.read_text())
    md = payload.get("model_metadata", {})
    source = md.get("source_file", "")
    if not source:
        raise SystemExit(f"{json_path}: missing model_metadata.source_file")

    library_id = library_id_from_source(source)
    out_dir = TRIBE_DIR / library_id
    preds_path = out_dir / "preds.npy"
    if preds_path.exists() and not force:
        print(f"  [skip] {library_id}: preds.npy already exists (use --force to overwrite)")
        return library_id

    out_dir.mkdir(parents=True, exist_ok=True)

    preds_list = payload.get("neural_predictions") or []
    if not preds_list:
        raise SystemExit(f"{json_path}: missing neural_predictions")

    preds = np.asarray(preds_list, dtype=np.float32)
    if preds.ndim != 2 or preds.shape[1] != md.get("n_vertices", 20484):
        raise SystemExit(f"{json_path}: unexpected predictions shape {preds.shape}; "
                         f"expected (T, {md.get('n_vertices')})")

    np.save(preds_path, preds)
    metadata = {
        "shape": list(preds.shape),
        "dtype": "float32",
        "tr_seconds": 1.0,
        "n_vertices": int(preds.shape[1]),
        "source_file": source,
        "imported_from": json_path.name,
        "model_name": md.get("model_name", "tribe_v2"),
    }
    (out_dir / "metadata.json").write_text(json.dumps(metadata, indent=2))

    # Build profile.json from preds. neuromarketing_profile.build_profile
    # requires the preds array, the ROI mask dict, and an IndiaContext.
    sys.path.insert(0, str(ROOT / "4_tribe"))
    from neuromarketing_profile import IndiaContext, build_profile, REQUIRED_ROIS  # noqa: E402
    from dataclasses import asdict

    roi_path = ROOT / "data" / "roi_mask_fsaverage5.npz"
    roi_file = np.load(roi_path)
    roi = {k: roi_file[k] for k in roi_file.files}
    missing = REQUIRED_ROIS - set(roi.keys())
    if missing:
        raise SystemExit(f"ROI mask missing regions: {sorted(missing)}")

    ctx = IndiaContext(
        platform="reels",
        language="hindi_english_mix",
        has_music=True,
        has_voiceover=True,
        has_celebrity=False,
        festive_context=False,
    )
    profile = build_profile(preds, roi, ctx=ctx)
    profile["preds_path"] = str(preds_path.resolve())
    profile["preds_shape"] = list(preds.shape)
    profile["context"] = asdict(ctx)
    (out_dir / "profile.json").write_text(json.dumps(profile, indent=2, default=float))

    print(f"  [ok]   {library_id}: shape={preds.shape}, "
          f"profile written ({len(profile)} top-level keys)")
    return library_id


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("paths", nargs="+", help="One or more Colab JSON outputs")
    ap.add_argument("--force", action="store_true",
                    help="Overwrite existing preds.npy/profile.json")
    ap.add_argument("--no-rebuild", action="store_true",
                    help="Skip graph_model cache rebuild")
    args = ap.parse_args()

    imported = []
    for p_str in args.paths:
        p = Path(p_str)
        if not p.exists():
            print(f"  [miss] {p_str} not found")
            continue
        try:
            imported.append(import_one(p, force=args.force))
        except SystemExit as e:
            print(f"  [err]  {p_str}: {e}")
        except Exception as e:
            print(f"  [err]  {p_str}: {e}")

    if imported and not args.no_rebuild:
        print("\nRebuilding graph_model cache...")
        sys.path.insert(0, str(ROOT / "tools"))
        from graph_models import build_graph_model  # noqa: E402
        # Wipe affected caches first so the cohort_average recomputes correctly
        for lib_id in imported:
            cache = ROOT / "data" / "graph_models" / f"{lib_id}.json"
            if cache.exists():
                cache.unlink()
        # Force-refresh ALL existing models so cohort_average reflects new members
        cache_dir = ROOT / "data" / "graph_models"
        for cache in cache_dir.glob("*.json"):
            cache.unlink()
        for d in (ROOT / "data" / "tribe_predictions").iterdir():
            if not (d / "preds.npy").exists():
                continue
            m = build_graph_model(d.name, refresh=True, include_averages=True)
            ca = m.get("competitor_average", {})
            n = ca.get("composite", {}).get("n", 0) if ca else 0
            print(f"  rebuilt {d.name} ({m['kind']}, {m['category']}) — cohort n={n}")

    print("\nDone. Run `venv/bin/python3 tools/dashboard_data.py` to refresh dashboard.json.")


if __name__ == "__main__":
    main()
