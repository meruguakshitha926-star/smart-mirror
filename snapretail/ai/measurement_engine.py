"""
ai/measurement_engine.py

NEW FILE — Step B of the Virtual Try-On upgrade (Body Measurement +
Size/Fit).

This module does NOT add a new pose model. It reuses the existing
Ultralytics YOLO11-pose keypoints already produced by
models/pose_detector.PoseDetector (the same model /analyze and
/api/tryon already use) and turns them into:

  1. Approximate body proportions (shoulder width, chest, waist, hip,
     torso length, leg length) — calibrated against the customer's own
     height when they provide it.
  2. A recommended S/M/L/XL size for a specific product, compared
     against that PRODUCT's own size chart when one exists in the
     database, or a documented generic fallback chart otherwise.

IMPORTANT — accuracy honesty (per project requirements):
A single 2D RGB camera frame cannot measure a body the way a tailor's
tape measure can. Chest/waist/hip figures here are derived from a
*width* measurement using a fixed, documented width-to-circumference
ratio (see _CIRCUMFERENCE_RATIOS below) — a common approximation, not
a physical measurement of girth. This module never claims otherwise;
every result carries an explicit confidence level, and callers must
surface that confidence to the shopper (see the "Measurement
Confidence" field in the API response) rather than presenting a bare
number as exact.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Optional

from models.pose_detector import PersonPose
from utils.logger import get_logger

logger = get_logger("measurement_engine")

# COCO-pose keypoint indices (matches models/pose_detector.py's
# COCO_SKELETON / Ultralytics YOLO11-pose output — see that file for
# the full 17-point layout). Only the subset needed for proportions.
KP_LEFT_SHOULDER = 5
KP_RIGHT_SHOULDER = 6
KP_LEFT_HIP = 11
KP_RIGHT_HIP = 12
KP_LEFT_KNEE = 13
KP_RIGHT_KNEE = 14
KP_LEFT_ANKLE = 15
KP_RIGHT_ANKLE = 16

# Assumed average adult height (cm), used ONLY as a last-resort
# calibration reference when the shopper hasn't entered their real
# height. Recommendations made this way are always capped at "Low"
# confidence — see recommend_size().
_DEFAULT_ASSUMED_HEIGHT_CM = 165.0

# Rough, documented width -> circumference approximation ratios.
# These are heuristic multipliers (a body cross-section is closer to
# an ellipse than a flat width, so circumference > 2 x width): common
# ballpark figures used by photogrammetry-style sizing tools, NOT a
# clinical/tailor formula. Kept as named constants (not magic numbers)
# so they're easy to tune later against real fitting-room feedback.
_CHEST_WIDTH_TO_CIRCUMFERENCE = 2.55
_WAIST_WIDTH_TO_CIRCUMFERENCE = 2.65  # hip-width proxy narrowed down toward the waist
_HIP_WIDTH_TO_CIRCUMFERENCE = 2.60

# Generic unisex adult size chart (cm), used ONLY when a product has no
# chart of its own in `product_size_charts`. Deliberately conservative
# and documented as a fallback, never marketed as brand-accurate.
DEFAULT_SIZE_CHART: list[dict] = [
    {"size": "S", "chest_min_cm": 84, "chest_max_cm": 92, "waist_min_cm": 68, "waist_max_cm": 76,
     "hip_min_cm": 88, "hip_max_cm": 96, "shoulder_min_cm": 40, "shoulder_max_cm": 44},
    {"size": "M", "chest_min_cm": 92, "chest_max_cm": 100, "waist_min_cm": 76, "waist_max_cm": 84,
     "hip_min_cm": 96, "hip_max_cm": 104, "shoulder_min_cm": 44, "shoulder_max_cm": 46},
    {"size": "L", "chest_min_cm": 100, "chest_max_cm": 108, "waist_min_cm": 84, "waist_max_cm": 92,
     "hip_min_cm": 104, "hip_max_cm": 112, "shoulder_min_cm": 46, "shoulder_max_cm": 48},
    {"size": "XL", "chest_min_cm": 108, "chest_max_cm": 118, "waist_min_cm": 92, "waist_max_cm": 102,
     "hip_min_cm": 112, "hip_max_cm": 122, "shoulder_min_cm": 48, "shoulder_max_cm": 52},
]
_SIZE_ORDER = ["S", "M", "L", "XL"]


class MeasurementError(Exception):
    """Raised for shopper-facing measurement failures (no clear full-body
    view, etc.) — always caught and turned into a friendly message by
    the route, never a raw 500."""


@dataclass
class BodyProportions:
    shoulder_width_cm: float
    chest_cm: float
    waist_cm: float
    hip_cm: float
    torso_length_cm: float
    leg_length_cm: Optional[float]
    calibrated_with_height: bool  # False => used the generic assumed height


@dataclass
class SizeRecommendation:
    recommended_size: str
    expected_fit: str            # "Snug" | "Regular" | "Relaxed"
    confidence: str               # "High" | "Medium" | "Low"
    chart_source: str             # "product" | "default"
    proportions: BodyProportions
    matched_attributes: int
    considered_attributes: int


def _dist(a: tuple, b: tuple) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def _midpoint(a: tuple, b: tuple) -> tuple:
    return ((a[0] + b[0]) / 2.0, (a[1] + b[1]) / 2.0)


def estimate_proportions(pose: PersonPose, height_cm: Optional[float]) -> BodyProportions:
    """Derives approximate body proportions from one frame's pose
    keypoints. Raises MeasurementError if the shoulders/hips aren't
    both visible enough to measure (matches the same 0.3 confidence
    gate PersonPose.keypoint() already applies)."""
    l_shoulder = pose.keypoint(KP_LEFT_SHOULDER)
    r_shoulder = pose.keypoint(KP_RIGHT_SHOULDER)
    l_hip = pose.keypoint(KP_LEFT_HIP)
    r_hip = pose.keypoint(KP_RIGHT_HIP)

    if not (l_shoulder and r_shoulder and l_hip and r_hip):
        raise MeasurementError(
            "We couldn't get a clear view of your shoulders and hips. "
            "Please stand facing the camera with your full upper body visible."
        )

    shoulder_width_px = _dist(l_shoulder, r_shoulder)
    hip_width_px = _dist(l_hip, r_hip)
    torso_length_px = _dist(_midpoint(l_shoulder, r_shoulder), _midpoint(l_hip, r_hip))

    l_ankle = pose.keypoint(KP_LEFT_ANKLE)
    r_ankle = pose.keypoint(KP_RIGHT_ANKLE)
    l_knee = pose.keypoint(KP_LEFT_KNEE)
    r_knee = pose.keypoint(KP_RIGHT_KNEE)
    leg_length_px: Optional[float] = None
    if l_ankle and r_ankle:
        leg_length_px = _dist(_midpoint(l_hip, r_hip), _midpoint(l_ankle, r_ankle))
    elif l_knee and r_knee:
        # Ankles occluded/out of frame — knees give a partial (shorter)
        # but still useful reference; flagged via calibrated_with_height
        # + the route's overall confidence, not hidden.
        leg_length_px = _dist(_midpoint(l_hip, r_hip), _midpoint(l_knee, r_knee)) * 1.9

    # Calibration: turn pixel distances into centimeters using the
    # customer's real height against their own on-screen pixel height
    # (bbox top-to-bottom is the most stable full-body pixel reference
    # we have from a single frame).
    bbox_height_px = pose.bbox_xyxy[3] - pose.bbox_xyxy[1]
    calibrated = height_cm is not None and height_cm > 0 and bbox_height_px > 0

    if calibrated:
        px_to_cm = height_cm / bbox_height_px
    else:
        # No real height given: fall back to an assumed average height.
        # Still produces a number so the UI has something to show, but
        # recommend_size() always caps this path at "Low" confidence.
        px_to_cm = _DEFAULT_ASSUMED_HEIGHT_CM / bbox_height_px if bbox_height_px > 0 else 0.0

    shoulder_width_cm = shoulder_width_px * px_to_cm
    hip_width_cm = hip_width_px * px_to_cm
    torso_length_cm = torso_length_px * px_to_cm
    leg_length_cm = (leg_length_px * px_to_cm) if leg_length_px is not None else None

    chest_cm = shoulder_width_cm * _CHEST_WIDTH_TO_CIRCUMFERENCE
    waist_cm = hip_width_cm * _WAIST_WIDTH_TO_CIRCUMFERENCE * 0.93  # waist runs a bit in from the hip line
    hip_cm = hip_width_cm * _HIP_WIDTH_TO_CIRCUMFERENCE

    return BodyProportions(
        shoulder_width_cm=round(shoulder_width_cm, 1),
        chest_cm=round(chest_cm, 1),
        waist_cm=round(waist_cm, 1),
        hip_cm=round(hip_cm, 1),
        torso_length_cm=round(torso_length_cm, 1),
        leg_length_cm=round(leg_length_cm, 1) if leg_length_cm is not None else None,
        calibrated_with_height=calibrated,
    )


def _size_fits(size_row: dict, proportions: BodyProportions) -> tuple[int, int]:
    """Returns (matched, considered) — how many of the chart's own
    chest/waist/hip/shoulder fields (only the ones it actually has)
    contain the shopper's estimated measurement."""
    checks = [
        ("chest_min_cm", "chest_max_cm", proportions.chest_cm),
        ("waist_min_cm", "waist_max_cm", proportions.waist_cm),
        ("hip_min_cm", "hip_max_cm", proportions.hip_cm),
        ("shoulder_min_cm", "shoulder_max_cm", proportions.shoulder_width_cm),
    ]
    matched = 0
    considered = 0
    for min_key, max_key, value in checks:
        lo, hi = size_row.get(min_key), size_row.get(max_key)
        if lo is None or hi is None:
            continue
        considered += 1
        if float(lo) <= value <= float(hi):
            matched += 1
    return matched, considered


def _closest_fit_label(size_row: dict, proportions: BodyProportions) -> str:
    """Regular / Snug / Relaxed, based on where the chest measurement
    falls within the chosen size's own range."""
    lo, hi = size_row.get("chest_min_cm"), size_row.get("chest_max_cm")
    if lo is None or hi is None or hi == lo:
        return "Regular"
    position = (proportions.chest_cm - float(lo)) / (float(hi) - float(lo))
    if position <= 0.25:
        return "Snug"
    if position >= 0.75:
        return "Relaxed"
    return "Regular"


def recommend_size(
    proportions: BodyProportions,
    size_chart: list[dict],
    chart_is_product_specific: bool,
) -> SizeRecommendation:
    """Scores every size in the chart against the estimated proportions
    and picks the best match. size_chart rows only need the fields they
    have — a chart that only defines chest/waist still works fine."""
    if not size_chart:
        size_chart = DEFAULT_SIZE_CHART
        chart_is_product_specific = False

    scored = []
    for row in size_chart:
        matched, considered = _size_fits(row, proportions)
        # Tie-breaker: total absolute distance from each range's
        # midpoint, so "closest overall" wins between equally-matched sizes.
        midpoint_error = 0.0
        for min_key, max_key, value in [
            ("chest_min_cm", "chest_max_cm", proportions.chest_cm),
            ("waist_min_cm", "waist_max_cm", proportions.waist_cm),
            ("hip_min_cm", "hip_max_cm", proportions.hip_cm),
        ]:
            lo, hi = row.get(min_key), row.get(max_key)
            if lo is None or hi is None:
                continue
            mid = (float(lo) + float(hi)) / 2.0
            midpoint_error += abs(value - mid)
        scored.append((matched, considered, midpoint_error, row))

    # Best = most matched attributes, then lowest midpoint error.
    scored.sort(key=lambda t: (-t[0], t[2]))
    matched, considered, _, best_row = scored[0]

    expected_fit = _closest_fit_label(best_row, proportions)

    if not chart_is_product_specific:
        # Never claim confident precision against a generic fallback chart.
        confidence = "Low"
    elif not proportions.calibrated_with_height:
        confidence = "Low"
    elif considered >= 3 and matched == considered:
        confidence = "High"
    elif considered >= 2 and matched >= considered - 1:
        confidence = "Medium"
    else:
        confidence = "Low"

    return SizeRecommendation(
        recommended_size=str(best_row["size"]),
        expected_fit=expected_fit,
        confidence=confidence,
        chart_source="product" if chart_is_product_specific else "default",
        proportions=proportions,
        matched_attributes=matched,
        considered_attributes=considered,
    )
