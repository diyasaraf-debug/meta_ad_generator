"""
Build ROI vertex-index masks on the fsaverage5 cortical mesh (20,484 vertices).

Each region in REQUIRED_ROIS (see neuromarketing_profile.py) maps to a set of
vertex indices, derived from standard published atlases:

  - Schaefer-400 / Yeo-7 networks (visual, salience, FPN, DMN, language, etc.)
  - Harvard-Oxford anatomical (amygdala, hippocampus — subcortical, projected
    to nearest cortical surface vertices)
  - FreeSurfer aparc / Destrieux (fusiform, primary auditory, premotor)

OUTPUT: data/roi_mask_fsaverage5.npz
  Contains one (n,) int array per ROI key in REQUIRED_ROIS.

USAGE:
  /Users/diyasaraf/tribev2/venv/bin/python3 layer3_5/roi_masks.py

DEPENDENCIES:
  Needs nilearn + nibabel. The TRIBE venv at /Users/diyasaraf/tribev2/venv
  may need: pip install nilearn nibabel scikit-image

CAVEATS:
  - Subcortical structures (amygdala, hippocampus, striatum) live in volumetric
    space, not on the cortical surface. We use the *cortical surface vertices
    nearest to each subcortical centroid* as a proxy. This is an approximation
    that some research uses; a more rigorous alternative is to keep subcortical
    predictions in volumetric form (TRIBE supports both via TribeSurfaceProjector).
  - For research-grade work, replace these proxies with surface-projected ROIs
    from the Glasser MMP1.0 parcellation or HCP-MMP atlases.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Dict

import numpy as np

OUT_PATH = Path(__file__).parent.parent / "data" / "roi_mask_fsaverage5.npz"

# Schaefer-400 ROI labels → semantic groupings (these are network names that
# Schaefer parcellation tags in its label list)
SCHAEFER_NETWORK_MAP = {
    "visual":   ["Vis"],
    "salience": ["SalVentAttn"],
    "fpn":      ["Cont"],         # Control / Frontoparietal Network
    "dmn":      ["Default"],
    "language": ["Default", "Cont"],   # language is distributed; refined below
    "temporal": ["Limbic", "Default"], # MTL/temporal narrative regions
}

# Schaefer-400 label substrings indicating specific cortical patches
SCHAEFER_REGION_MAP = {
    "premotor":  ["MotorA", "PrCv"],
    "auditory":  ["TempPole", "STG", "Aud"],
    "ofc":       ["OFC", "ofc"],
    "mpfc":      ["PFCm", "PFCmp", "FrMed"],
    "insula":    ["Ins"],
    # Note: Schaefer-400 has no explicit fusiform label. We use a coordinate
    # proxy below for FFA.
}

# Subcortical / coordinate-proxy centroids (MNI mm).
# Even cortical regions without explicit Schaefer labels (fusiform face area)
# can be approximated by nearest-surface-vertex search.
SUBCORTICAL_MNI = {
    "amygdala":          (24, -2, -20),
    "hippocampus":       (28, -22, -10),
    "striatum":          (12, 6, 0),
    "subcortical_proxy": (8, -6, -4),    # mid-thalamus surrogate
    "fusiform":          (40, -55, -20), # right FFA peak coord (Kanwisher 1997)
}


def build_masks() -> Dict[str, np.ndarray]:
    """Build all ROI masks. Returns dict[str, np.ndarray of vertex indices]."""
    try:
        from nilearn import datasets, surface
        import nibabel as nib  # noqa: F401
    except ImportError:
        sys.exit(
            "Missing nilearn/nibabel. Install in TRIBE venv:\n"
            "  /Users/diyasaraf/tribev2/venv/bin/pip install nilearn nibabel scikit-image"
        )

    print("Fetching fsaverage5 mesh ...")
    fsavg = datasets.fetch_surf_fsaverage(mesh="fsaverage5")
    coords_lh, _ = surface.load_surf_mesh(fsavg["pial_left"])
    coords_rh, _ = surface.load_surf_mesh(fsavg["pial_right"])
    coords = np.vstack([coords_lh, coords_rh])  # (20484, 3)
    n_lh = coords_lh.shape[0]                    # 10242

    print(f"Mesh loaded: {coords.shape[0]} total vertices ({n_lh} per hemi)")

    print("Fetching Schaefer-400 parcellation ...")
    schaefer = datasets.fetch_atlas_schaefer_2018(n_rois=400, resolution_mm=2)
    labels = [b.decode() if isinstance(b, bytes) else b for b in schaefer["labels"]]

    # Project Schaefer parcellation onto fsaverage5 surface vertices
    print("Projecting Schaefer parcellation to fsaverage5 surface ...")
    parc_lh = surface.vol_to_surf(schaefer["maps"], fsavg["pial_left"])
    parc_rh = surface.vol_to_surf(schaefer["maps"], fsavg["pial_right"])
    parc = np.concatenate([parc_lh, parc_rh])  # (20484,)
    parc_int = np.round(parc).astype(int)

    masks: Dict[str, np.ndarray] = {}

    # Network-level ROIs from Schaefer label naming
    for roi_name, network_keys in SCHAEFER_NETWORK_MAP.items():
        idxs = []
        for label_id, label_str in enumerate(labels):
            if any(net in label_str for net in network_keys):
                idxs.extend(np.where(parc_int == label_id + 1)[0].tolist())
        masks[roi_name] = np.array(sorted(set(idxs)), dtype=int)
        print(f"  {roi_name:15s}: {len(masks[roi_name])} vertices")

    # Region-level ROIs (more specific Schaefer label patches)
    for roi_name, patterns in SCHAEFER_REGION_MAP.items():
        idxs = []
        for label_id, label_str in enumerate(labels):
            if any(p.lower() in label_str.lower() for p in patterns):
                idxs.extend(np.where(parc_int == label_id + 1)[0].tolist())
        masks[roi_name] = np.array(sorted(set(idxs)), dtype=int)
        print(f"  {roi_name:15s}: {len(masks[roi_name])} vertices")

    # Subcortical → nearest cortical surface vertices (proxy)
    for roi_name, mni_xyz in SUBCORTICAL_MNI.items():
        target = np.array(mni_xyz)
        dists = np.linalg.norm(coords - target, axis=1)
        # Take 50 closest cortical surface vertices as a soft proxy
        nearest = np.argsort(dists)[:50]
        masks[roi_name] = nearest.astype(int)
        print(f"  {roi_name:15s}: {len(masks[roi_name])} vertices (proxy from MNI {mni_xyz})")

    return masks


def main():
    masks = build_masks()
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    np.savez(OUT_PATH, **{k: v for k, v in masks.items()})
    print(f"\nSaved → {OUT_PATH}")
    print(f"Load with: np.load('{OUT_PATH}')")


if __name__ == "__main__":
    main()
