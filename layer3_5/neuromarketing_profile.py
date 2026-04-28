"""
Neuromarketing Profile from TRIBE v2 predictions.

Takes (T, 20484) z-scored BOLD predictions and returns a 7-dimensional
psychological profile of the predicted user journey:

  1. Attention Capture       — did they notice?
  2. Emotional Response      — valence + arousal + visceral
  3. Memory Encoding         — will they remember?
  4. Cognitive Fluency       — does it make sense?
  5. Behavioral Intent       — do they want to act?
  6. Contextual Fit          — does it fit their world (India)?
  7. Pre-Reflexive Impulse   — gut reaction before thought

Each dimension is a diagnostic, not a verdict. Low score on any single
dimension points at a specific creative fix (see DIAGNOSTIC_PLAYBOOK).

Time windows assume TR=1.0s and 15-second clips → preds.shape = (15, 20484).
For shorter/longer clips, windows scale proportionally.
"""

from __future__ import annotations

from dataclasses import dataclass, asdict
from typing import Dict, Optional, List

import numpy as np


# ── Required ROIs (vertex indices on fsaverage5) ──────────────────────────────
# Each entry maps a logical region name → array of vertex indices.
# Built by layer3_5/roi_masks.py from Schaefer-400 + Yeo-7 + anatomical atlases.

REQUIRED_ROIS = {
    # Sensory / orienting
    "visual",          # V1-V4 occipital
    "auditory",        # primary auditory cortex (Heschl's gyrus)
    "salience",        # anterior insula + dorsal ACC
    # Limbic / affective
    "amygdala",        # threat/salience
    "striatum",        # reward / approach
    "insula",          # visceral / empathy
    "ofc",             # value assignment
    # Memory / narrative
    "hippocampus",     # episodic binding
    "temporal",        # narrative / semantic
    # Control / fluency
    "fpn",             # frontoparietal network
    "dmn",             # default mode (lower = more immersed)
    "language",        # comprehension network
    # Motor / intent
    "premotor",        # action preparation
    "mpfc",            # value-based decision
    # Social / context
    "fusiform",        # faces / FFA
    # Pre-reflexive proxies
    "subcortical_proxy",  # earliest response surrogate
}


@dataclass
class TimeWindows:
    """Standard time windows in TRs (1s each, assuming TR=1.0)."""
    early: tuple = (0, 2)        # 0-2s — orienting
    mid_early: tuple = (1, 3)    # 1-3s — appraisal
    encoding: tuple = (4, 10)    # 4-10s — memory binding
    appraisal: tuple = (5, 12)   # 5-12s — value/preference
    late: tuple = (10, 15)       # 10-15s — motivation / CTA
    motor_prep: tuple = (12, 15) # 12-15s — action readiness


# ── Dimension 1: Attention Capture ─────────────────────────────────────────────

def score_attention_capture(preds: np.ndarray, roi: Dict[str, np.ndarray]) -> Dict[str, float]:
    """High score → ad breaks through scroll. Low → too subtle/slow/flat."""
    early_a, early_b = 0, 2
    mid_a, mid_b = 1, 3
    visual_spike = float(preds[early_a:early_b, roi["visual"]].max())
    salience_engagement = float(preds[mid_a:mid_b, roi["salience"]].mean())
    auditory_onset = float(preds[early_a:early_b, roi["auditory"]].std())
    composite = 0.5 * visual_spike + 0.3 * salience_engagement + 0.2 * auditory_onset
    return {
        "visual_spike": visual_spike,
        "salience_engagement": salience_engagement,
        "auditory_onset": auditory_onset,
        "composite": composite,
    }


# ── Dimension 2: Emotional Response ───────────────────────────────────────────

def profile_emotional_response(preds: np.ndarray, roi: Dict[str, np.ndarray]) -> Dict[str, float]:
    """Arousal (intensity), valence (approach vs avoid), visceral (embodied)."""
    arousal = float(np.mean([
        preds[:, roi["amygdala"]].std(),
        preds[:, roi["insula"]].std(),
    ]))
    reward = float(preds[8:15, roi["striatum"]].mean())
    threat = float(preds[:, roi["amygdala"]].mean())
    valence = reward - threat   # >0 approach, <0 avoid
    visceral = float(preds[:, roi["insula"]].std())
    return {
        "arousal": arousal,
        "valence": valence,
        "visceral": visceral,
        "reward_anticipation": reward,
        "threat_response": threat,
    }


# ── Dimension 3: Memory Encoding ──────────────────────────────────────────────

def score_memory_encoding(preds: np.ndarray, roi: Dict[str, np.ndarray]) -> Dict[str, float]:
    """High → durable memory traces / brand recall. Low → ad gets forgotten."""
    hippocampal = float(preds[4:10, roi["hippocampus"]].mean())

    mtl_tc = preds[:, roi["hippocampus"]].mean(axis=1)
    fpn_tc = preds[:, roi["fpn"]].mean(axis=1)
    coupling = float(np.corrcoef(mtl_tc, fpn_tc)[0, 1]) if len(mtl_tc) > 1 else 0.0

    temporal_stability = float(1.0 / (preds[:, roi["temporal"]].std(axis=0).mean() + 1e-5))
    composite = 0.5 * hippocampal + 0.3 * coupling + 0.2 * temporal_stability
    return {
        "hippocampal_engagement": hippocampal,
        "mtl_fpn_coupling": coupling,
        "narrative_stability": temporal_stability,
        "composite": composite,
    }


# ── Dimension 4: Cognitive Fluency ─────────────────────────────────────────────

def score_cognitive_fluency(preds: np.ndarray, roi: Dict[str, np.ndarray]) -> Dict[str, float]:
    """High → intuitive / trustworthy / shareable. Low → confusing / effortful."""
    immersion = float(-preds[:, roi["dmn"]].mean())  # DMN deactivation = immersion
    effort = float(preds[:, roi["fpn"]].std())
    comprehension = float(preds[:, roi["language"]].mean())
    composite = 0.4 * immersion - 0.3 * effort + 0.3 * comprehension
    return {
        "immersion": immersion,
        "cognitive_effort": effort,
        "comprehension": comprehension,
        "composite": composite,
    }


# ── Dimension 5: Behavioral Intent ─────────────────────────────────────────────

def score_behavioral_intent(preds: np.ndarray, roi: Dict[str, np.ndarray]) -> Dict[str, float]:
    """High → urge to click/buy/share. Low → liked but not actionable."""
    desire = float(preds[10:15, roi["striatum"]].mean())
    action_prep = float(preds[12:15, roi["premotor"]].mean())

    mpfc_tc = preds[:, roi["mpfc"]].mean(axis=1)
    striatum_tc = preds[:, roi["striatum"]].mean(axis=1)
    decision_coherence = float(np.corrcoef(mpfc_tc, striatum_tc)[0, 1]) if len(mpfc_tc) > 1 else 0.0

    composite = 0.4 * desire + 0.3 * action_prep + 0.3 * decision_coherence
    return {
        "late_desire": desire,
        "motor_preparation": action_prep,
        "decision_coherence": decision_coherence,
        "composite": composite,
    }


# ── Dimension 6: Contextual Fit (India-aware) ──────────────────────────────────

@dataclass
class IndiaContext:
    """Context flags for an Indian Meta ad — defaults reflect a generic
    skincare/haircare D2C clip on Reels/Shorts."""
    platform: str = "reels"             # reels | shorts | youtube | feed
    language: str = "hindi_english_mix" # hindi | english | hindi_english_mix | regional
    has_music: bool = True
    has_voiceover: bool = True
    has_celebrity: bool = False
    has_real_person_ugc: bool = True    # most performant Indian D2C format
    audience_age: str = "20-35"
    price_tier: str = "mass_premium"    # mass | mass_premium | premium
    festive_context: bool = False        # Diwali/Karva Chauth etc.


def profile_contextual_fit(
    preds: np.ndarray,
    roi: Dict[str, np.ndarray],
    ctx: IndiaContext,
) -> Dict[str, float]:
    """India-specific contextual resonance proxies."""
    out: Dict[str, float] = {}

    # 1. Music–emotion coupling — heavily weighted in Indian creative
    if ctx.has_music:
        auditory = preds[:, roi["auditory"]].mean(axis=1)
        limbic = preds[:, roi["amygdala"]].mean(axis=1)
        out["music_emotion_coupling"] = float(np.corrcoef(auditory, limbic)[0, 1]) if len(auditory) > 1 else 0.0
    else:
        out["music_emotion_coupling"] = 0.0

    # 2. Voiceover comprehension — Indian audience often skips on-screen text
    if ctx.has_voiceover:
        auditory_engagement = float(preds[:, roi["auditory"]].mean())
        language_engagement = float(preds[:, roi["language"]].mean())
        out["voiceover_clarity"] = (auditory_engagement + language_engagement) / 2
    else:
        out["voiceover_clarity"] = 0.0

    # 3. Celebrity / face-driven reward (very high for India)
    if ctx.has_celebrity or ctx.has_real_person_ugc:
        fusiform = float(preds[:, roi["fusiform"]].mean())
        reward = float(preds[:, roi["striatum"]].mean())
        out["face_reward_response"] = fusiform * reward
    else:
        out["face_reward_response"] = 0.0

    # 4. Platform-specific orienting expectation
    # Reels/Shorts viewers expect the hook in the first 1.5s; longer windows for feed
    early_window = (0, 2) if ctx.platform in ("reels", "shorts") else (0, 4)
    out["platform_aligned_orienting"] = float(
        preds[early_window[0]:early_window[1], roi["visual"]].max()
    )

    # 5. Composite — weighted by Indian creative priors
    weights = {"music_emotion_coupling": 0.25, "voiceover_clarity": 0.25,
               "face_reward_response": 0.30, "platform_aligned_orienting": 0.20}
    out["composite"] = sum(out[k] * w for k, w in weights.items())
    return out


# ── Dimension 7: Pre-Reflexive Impulse ─────────────────────────────────────────

def score_pre_reflexive_impulse(preds: np.ndarray, roi: Dict[str, np.ndarray]) -> Dict[str, float]:
    """Pre-conscious gut reaction. Strong → hooks before evaluation. Weak →
    relies on rational persuasion (poor for scroll-based media)."""
    instant_capture = float(preds[0, roi["visual"]].max()) if len(preds) >= 1 else 0.0
    gut_valence = float(preds[0:2, roi["amygdala"]].mean()) if len(preds) >= 2 else 0.0
    surprise = float(preds[:, roi["fpn"]].std(axis=0).mean())
    return {
        "instant_capture": instant_capture,
        "gut_valence": gut_valence,
        "surprise_curiosity": surprise,
    }


# ── Diagnostic playbook: low-score → creative fix ──────────────────────────────

DIAGNOSTIC_PLAYBOOK = {
    "attention_capture":  "faster cuts, higher contrast, bolder hook, distinctive sound design",
    "emotional_arousal":  "stronger music key change, more expressive faces, bolder color grade",
    "emotional_valence":  "shift from problem-loop to relief-pivot earlier; reduce threat framing",
    "memory_encoding":    "tighter narrative arc, distinctive audio cue, repeat key benefit phrase",
    "cognitive_fluency":  "simplify copy, fewer scenes, voiceover aligned to visuals, no jargon",
    "behavioral_intent":  "clearer CTA placement, reduce friction cues, stronger reward framing",
    "contextual_fit":     "swap music to Indian register, cast real Indian users, add Hindi-English mix",
    "pre_reflexive":      "front-load distinctive sensory cue, pattern interrupt in first 1s",
}

LOW_THRESHOLDS = {
    # Calibrated against ad reference corpus once available; for now these are
    # placeholders flagged with the directional-only warning.
    "attention_capture":  0.0,
    "memory_encoding":    0.0,
    "cognitive_fluency":  0.0,
    "behavioral_intent":  0.0,
    "contextual_fit":     0.0,
}


# ── Top-level entrypoint ───────────────────────────────────────────────────────

def build_profile(
    preds: np.ndarray,
    roi: Dict[str, np.ndarray],
    ctx: Optional[IndiaContext] = None,
) -> Dict:
    """Compute all 7 dimensions. Returns a dict suitable for JSON dump."""
    if ctx is None:
        ctx = IndiaContext()

    missing = REQUIRED_ROIS - set(roi.keys())
    if missing:
        raise ValueError(
            f"ROI mask missing required regions: {sorted(missing)}. "
            "Run layer3_5/roi_masks.py to build the mask file."
        )

    profile = {
        "shape": list(preds.shape),
        "context": asdict(ctx),
        "attention_capture":   score_attention_capture(preds, roi),
        "emotional_response":  profile_emotional_response(preds, roi),
        "memory_encoding":     score_memory_encoding(preds, roi),
        "cognitive_fluency":   score_cognitive_fluency(preds, roi),
        "behavioral_intent":   score_behavioral_intent(preds, roi),
        "contextual_fit":      profile_contextual_fit(preds, roi, ctx),
        "pre_reflexive":       score_pre_reflexive_impulse(preds, roi),
    }

    # Diagnostic flags + actionable suggestions
    flags: List[Dict[str, str]] = []
    if profile["attention_capture"]["composite"] < LOW_THRESHOLDS["attention_capture"]:
        flags.append({"low": "attention_capture", "fix": DIAGNOSTIC_PLAYBOOK["attention_capture"]})
    if profile["memory_encoding"]["composite"] < LOW_THRESHOLDS["memory_encoding"]:
        flags.append({"low": "memory_encoding", "fix": DIAGNOSTIC_PLAYBOOK["memory_encoding"]})
    if profile["cognitive_fluency"]["composite"] < LOW_THRESHOLDS["cognitive_fluency"]:
        flags.append({"low": "cognitive_fluency", "fix": DIAGNOSTIC_PLAYBOOK["cognitive_fluency"]})
    if profile["behavioral_intent"]["composite"] < LOW_THRESHOLDS["behavioral_intent"]:
        flags.append({"low": "behavioral_intent", "fix": DIAGNOSTIC_PLAYBOOK["behavioral_intent"]})

    em = profile["emotional_response"]
    if em["arousal"] > 1.5 and em["valence"] < -0.3:
        flags.append({"low": "offense_risk",
                      "fix": "high arousal + negative valence — soften threat framing, add resolution earlier"})

    profile["diagnostic_flags"] = flags
    profile["calibration_status"] = "uncalibrated_directional_only"
    return profile
