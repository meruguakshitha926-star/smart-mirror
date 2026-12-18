"""
ai/free_tryon.py
Virtual try-on with NO paid API, NO API key, and NO per-call cost.

Built from free, open-source pieces that already run on this machine:

  1. rembg (u2netp model) - free, open-source background removal, used
     to cut the garment out of its product photo. The model is a small
     (~4.5MB) one-time download from the rembg GitHub release the first
     time it's used, then cached locally at ~/.rembg - no network call
     per try-on after that, no account, no key.
  2. The existing YOLO11-Pose detector (already loaded for /analyze) -
     used to find the shopper's shoulder/hip/ankle keypoints in their
     photo, for body-worn garments (dresses, shirts/tops, pants).
  3. MediaPipe Face Landmarker - used ONLY for earrings/small
     accessories. Landmark-based compositing (not a full-body diffusion
     pass) anchors the accessory near the detected ear position. Like
     rembg, its model file (~a few MB, "face_landmarker.task") is a
     one-time download that's cached locally afterwards
     (see _get_face_landmarker below for the cache path / override).
  4. OpenCV (already a dependency) - a perspective warp fits the
     garment cutout to body keypoints (or the accessory to ear
     landmarks), then it's alpha-composited onto the shopper's photo.

Honest scope: this is a fast, fully local geometric "how would this
roughly look on me" preview - proportional warp + blend onto the
photo - not a photorealistic, diffusion-model try-on (those need
multi-gigabyte models and a GPU, which isn't a "free, no credits"
proposition on typical hardware). It is deterministic, requires no
external paid service, and never sends a shopper's photo anywhere
over the network.

Category-aware processing (see run_free_tryon):
  - Dress            -> full torso+hip warp, extended below the hips
                         for a natural drape (original behavior,
                         unchanged for backward compatibility).
  - Shirt / Top       -> the SAME shoulder/hip anchoring, but the warp
                         is NOT extended past the hips, so a shirt
                         does not turn into a dress and the lower body
                         stays untouched.
  - Bottom (pants)    -> hip-to-ankle warp (falls back to hip-to-knee
                         if ankles aren't visible), leaving the torso
                         and face untouched.
  - Accessory /
    Earrings          -> no body warp at all. MediaPipe face landmarks
                         locate the ears; the accessory is scaled and
                         composited near each ear with alpha
                         transparency preserved, via
                         calculate_accessory_position() below.
  - Anything else
    (Footwear, unknown category, etc.) -> falls back to the exact
    original full-body warp so behavior for categories outside this
    upgrade's explicit scope is unchanged.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import cv2
import numpy as np

from utils.logger import get_logger

logger = get_logger("free_tryon")

_rembg_session = None  # lazy singleton - the model loads once, on first use
_face_landmarker = None  # lazy singleton - see _get_face_landmarker()


class TryOnError(Exception):
    """Raised for any expected try-on failure. The message is safe to
    show directly to the shopper."""


# ----------------------------------------------------------------------
# Garment cutout (background removal)
# ----------------------------------------------------------------------
def _get_rembg_session():
    global _rembg_session
    if _rembg_session is None:
        from rembg import new_session
        logger.info("Loading rembg background-removal model (first use, cached after)...")
        _rembg_session = new_session("u2netp")
        logger.info("rembg model ready.")
    return _rembg_session


# A cutout is treated as "degenerate" (rembg couldn't isolate a real
# garment) when the foreground covers almost the whole canvas — that's
# exactly the failure mode that used to reproduce the reported "flat
# rectangular box on the torso" symptom, because the *entire* product
# photo (background, borders, printed labels and all) would then get
# perspective-warped onto the shopper as if it were the garment. It's
# also treated as degenerate when essentially nothing was detected.
_MIN_FOREGROUND_FRACTION = 0.005
_MAX_FOREGROUND_FRACTION = 0.92


def _foreground_fraction(rgba: np.ndarray, alpha_threshold: int = 10) -> float:
    alpha = rgba[:, :, 3]
    return float(np.count_nonzero(alpha > alpha_threshold)) / float(alpha.size)


def _is_degenerate_cutout(rgba: np.ndarray, alpha_threshold: int = 10) -> bool:
    frac = _foreground_fraction(rgba, alpha_threshold)
    return frac < _MIN_FOREGROUND_FRACTION or frac > _MAX_FOREGROUND_FRACTION


def _corner_flood_fill_alpha(bgr: np.ndarray, tolerance: int = 18) -> np.ndarray:
    """Dependency-free fallback cutout for photos with a plain, mostly
    uniform backdrop (this covers both real studio product photography
    and the Pillow-generated placeholder images from
    utils/catalog_image_gen.py, which are exactly this shape). Floods
    inward from all four corners, treating any region color-similar to
    what it started from as background/transparent; everything else
    becomes opaque foreground. This is intentionally simple — it is a
    safety-net used only when rembg's own cutout looks unreliable, not
    a replacement for it."""
    h, w = bgr.shape[:2]
    flood_mask = np.zeros((h + 2, w + 2), dtype=np.uint8)
    bg_mask = np.zeros((h, w), dtype=np.uint8)
    work = bgr.copy()

    seeds = [(0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1)]
    for seed in seeds:
        # cv2.floodFill mutates `work` for pixels it fills; use a
        # throwaway mask per-seed then OR the results together so
        # differently-colored corners (e.g. a subtle gradient backdrop)
        # each get their own tolerance pass.
        this_mask = np.zeros((h + 2, w + 2), dtype=np.uint8)
        cv2.floodFill(
            work.copy(), this_mask, seed, 0,
            loDiff=(tolerance,) * 3, upDiff=(tolerance,) * 3,
            flags=cv2.FLOODFILL_MASK_ONLY | (255 << 8),
        )
        bg_mask |= this_mask[1:-1, 1:-1]

    alpha = np.where(bg_mask > 0, 0, 255).astype(np.uint8)
    # Erase small, isolated flecks of "foreground" left over from noise/
    # anti-aliased edges — a real garment silhouette is one large blob.
    contours, _ = cv2.findContours(alpha, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if contours:
        largest = max(contours, key=cv2.contourArea)
        cleaned = np.zeros_like(alpha)
        cv2.drawContours(cleaned, [largest], -1, 255, thickness=cv2.FILLED)
        alpha = cleaned

    rgba = cv2.cvtColor(bgr, cv2.COLOR_BGR2BGRA)
    rgba[:, :, 3] = alpha
    return rgba


def cutout_garment(garment_bytes: bytes) -> np.ndarray:
    """Removes the background from a garment product photo. Returns an
    RGBA numpy array (H, W, 4).

    rembg is the primary path, but its `u2netp` salient-object model is
    trained on photographs — it can fail to find any confident
    foreground on flat, non-photographic images (for example the
    Pillow-generated catalog placeholders), silently leaving alpha
    empty or near-fully-opaque everywhere. Previously that degenerate
    result was used as-is, so the ENTIRE product photo (background,
    outline, printed label) got warped onto the shopper — the
    "rectangular box on the torso" bug. Now a degenerate rembg result
    is detected and a local flood-fill fallback is tried instead; if
    that also can't find a plausible garment, try-on is refused with a
    clear message rather than compositing something that isn't a
    garment shape."""
    from rembg import remove

    try:
        session = _get_rembg_session()
        rgba_bytes = remove(garment_bytes, session=session)
    except Exception as exc:
        logger.exception("rembg background removal failed")
        raise TryOnError("Could not process the product photo for try-on.") from exc

    arr = np.frombuffer(rgba_bytes, dtype=np.uint8)
    img = cv2.imdecode(arr, cv2.IMREAD_UNCHANGED)
    if img is None or img.ndim != 3 or img.shape[2] != 4:
        raise TryOnError("Could not process the product photo for try-on.")

    if not _is_degenerate_cutout(img):
        return img

    logger.warning(
        "rembg cutout looked unreliable (foreground fraction=%.3f); "
        "trying local flood-fill fallback", _foreground_fraction(img),
    )
    original = cv2.imdecode(np.frombuffer(garment_bytes, dtype=np.uint8), cv2.IMREAD_COLOR)
    if original is None:
        raise TryOnError("Could not process the product photo for try-on.")

    fallback = _corner_flood_fill_alpha(original)
    if _is_degenerate_cutout(fallback):
        raise TryOnError(
            "This product's photo isn't clear enough for virtual try-on yet. "
            "Please try a different item, or ask an admin to upload a photo "
            "of the garment on a plain background."
        )
    return fallback


def _has_real_alpha_channel(rgba: Optional[np.ndarray], min_transparent_fraction: float = 0.01) -> bool:
    """True if the image already ships a meaningful (non-fully-opaque)
    alpha channel — i.e. it's already a proper cutout (a transparent
    PNG an admin uploaded), so re-running background removal on it
    would be wasted work and could only make the result worse."""
    if rgba is None or rgba.ndim != 3 or rgba.shape[2] != 4:
        return False
    alpha = rgba[:, :, 3]
    transparent_fraction = float(np.count_nonzero(alpha < 250)) / float(alpha.size)
    return transparent_fraction >= min_transparent_fraction


def get_garment_rgba(garment_bytes: bytes) -> np.ndarray:
    """Preferred entry point for turning a product photo into an RGBA
    cutout: if the admin already uploaded a transparent PNG (common for
    accessory/earring assets), use it directly and skip background
    removal entirely — this both preserves the original transparency
    exactly (a spec requirement for accessories) and avoids an
    unnecessary rembg pass. Otherwise falls back to cutout_garment()."""
    arr = np.frombuffer(garment_bytes, dtype=np.uint8)
    decoded = cv2.imdecode(arr, cv2.IMREAD_UNCHANGED)
    if _has_real_alpha_channel(decoded):
        return decoded
    return cutout_garment(garment_bytes)


def _garment_alpha_bbox(rgba: np.ndarray, alpha_threshold: int = 10) -> tuple:
    alpha = rgba[:, :, 3]
    ys, xs = np.where(alpha > alpha_threshold)
    if len(xs) == 0:
        return (0, 0, rgba.shape[1] - 1, rgba.shape[0] - 1)
    return (int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max()))


# ----------------------------------------------------------------------
# Body pose anchors (dress / shirt / pants)
# ----------------------------------------------------------------------
@dataclass
class BodyAnchors:
    left_shoulder: tuple
    right_shoulder: tuple
    left_hip: tuple
    right_hip: tuple


@dataclass
class LowerBodyAnchors:
    left_hip: tuple
    right_hip: tuple
    left_ankle: tuple
    right_ankle: tuple
    used_knees_fallback: bool = False


# COCO-pose keypoint indices (see models/pose_detector.py COCO_SKELETON)
_LEFT_SHOULDER, _RIGHT_SHOULDER = 5, 6
_LEFT_HIP, _RIGHT_HIP = 11, 12
_LEFT_KNEE, _RIGHT_KNEE = 13, 14
_LEFT_ANKLE, _RIGHT_ANKLE = 15, 16


def get_body_anchors(pose_detector, person_bgr: np.ndarray) -> Optional[BodyAnchors]:
    """Runs the existing pose model and pulls out the four keypoints
    needed to size/place an upper-body garment (dress/shirt/top).
    Returns None if a person with all four keypoints confidently
    visible wasn't found (caller turns this into a friendly error -
    never guesses at a fallback position)."""
    result = pose_detector.infer(person_bgr)
    person = result.primary_person
    if person is None:
        return None

    ls, rs = person.keypoint(_LEFT_SHOULDER), person.keypoint(_RIGHT_SHOULDER)
    lh, rh = person.keypoint(_LEFT_HIP), person.keypoint(_RIGHT_HIP)
    if not all([ls, rs, lh, rh]):
        return None
    return BodyAnchors(left_shoulder=ls, right_shoulder=rs, left_hip=lh, right_hip=rh)


def get_lower_body_anchors(pose_detector, person_bgr: np.ndarray) -> Optional[LowerBodyAnchors]:
    """Pulls out the hip + ankle keypoints needed to size/place pants.
    Ankles are frequently out of frame (waist-up photos), so this
    falls back to the knees (with a shorter, proportionally-scaled
    garment) rather than failing outright — the caller still gets a
    real result whenever hips + knees are visible, instead of a hard
    error."""
    result = pose_detector.infer(person_bgr)
    person = result.primary_person
    if person is None:
        return None

    lh, rh = person.keypoint(_LEFT_HIP), person.keypoint(_RIGHT_HIP)
    if not all([lh, rh]):
        return None

    la, ra = person.keypoint(_LEFT_ANKLE), person.keypoint(_RIGHT_ANKLE)
    if la and ra:
        return LowerBodyAnchors(left_hip=lh, right_hip=rh, left_ankle=la, right_ankle=ra)

    lk, rk = person.keypoint(_LEFT_KNEE), person.keypoint(_RIGHT_KNEE)
    if lk and rk:
        return LowerBodyAnchors(left_hip=lh, right_hip=rh, left_ankle=lk, right_ankle=rk, used_knees_fallback=True)

    return None


def _warp_and_composite(person_bgr: np.ndarray, garment_rgba: np.ndarray, dst_pts) -> np.ndarray:
    """Shared perspective-warp + alpha-blend step used by every
    body-worn category. `dst_pts` are the four destination points
    (top-left, top-right, bottom-right, bottom-left) the garment's
    bounding-box corners are mapped onto."""
    x1, y1, x2, y2 = _garment_alpha_bbox(garment_rgba)
    garment_crop = garment_rgba[y1:y2 + 1, x1:x2 + 1]
    gh, gw = garment_crop.shape[:2]
    if gh < 2 or gw < 2:
        raise TryOnError("The product photo doesn't have enough detail for try-on.")

    src_pts = np.float32([[0, 0], [gw - 1, 0], [gw - 1, gh - 1], [0, gh - 1]])
    matrix = cv2.getPerspectiveTransform(src_pts, np.float32(dst_pts))

    out_h, out_w = person_bgr.shape[:2]
    warped = cv2.warpPerspective(
        garment_crop, matrix, (out_w, out_h),
        flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=(0, 0, 0, 0),
    )

    warped_rgb = warped[:, :, :3].astype(np.float32)
    warped_alpha = warped[:, :, 3].astype(np.float32) / 255.0
    warped_alpha = cv2.GaussianBlur(warped_alpha, (7, 7), 0)[:, :, None]  # feather the edge

    person_f = person_bgr.astype(np.float32)
    composited = warped_rgb * warped_alpha + person_f * (1.0 - warped_alpha)
    return np.clip(composited, 0, 255).astype(np.uint8)


def composite_garment_on_person(
    person_bgr: np.ndarray,
    garment_rgba: np.ndarray,
    anchors: BodyAnchors,
    extend_below_hip_ratio: float = 0.55,
    widen_ratio: float = 0.16,
) -> np.ndarray:
    """Warps the garment cutout onto the person's photo: the garment's
    bounding-box corners are mapped onto the shoulder/hip keypoints
    (widened slightly, and extended below the hips by
    `extend_below_hip_ratio` for a natural drape) via a perspective
    transform, then alpha-blended in.

    `extend_below_hip_ratio` is what distinguishes a dress (extends
    well past the hips, ~0.55x the torso height) from a shirt/top
    (should stop at/near the waist, ~0.0-0.15x) — see
    run_free_tryon()'s category dispatch."""
    ls, rs, lh, rh = anchors.left_shoulder, anchors.right_shoulder, anchors.left_hip, anchors.right_hip
    torso_height = ((lh[1] + rh[1]) / 2.0) - ((ls[1] + rs[1]) / 2.0)
    extend = max(torso_height, 1.0) * extend_below_hip_ratio

    ext_lh = (lh[0], lh[1] + extend)
    ext_rh = (rh[0], rh[1] + extend)

    shoulder_dx = rs[0] - ls[0]
    ls_w = (ls[0] - shoulder_dx * widen_ratio, ls[1])
    rs_w = (rs[0] + shoulder_dx * widen_ratio, rs[1])
    hip_dx = ext_rh[0] - ext_lh[0]
    lh_w = (ext_lh[0] - hip_dx * widen_ratio, ext_lh[1])
    rh_w = (ext_rh[0] + hip_dx * widen_ratio, ext_rh[1])

    dst_pts = [ls_w, rs_w, rh_w, lh_w]
    return _warp_and_composite(person_bgr, garment_rgba, dst_pts)


def composite_pants_on_person(
    person_bgr: np.ndarray,
    garment_rgba: np.ndarray,
    anchors: LowerBodyAnchors,
    widen_ratio: float = 0.10,
    extend_below_ratio: float = 0.08,
) -> np.ndarray:
    """Warps a pants/bottoms cutout onto the hip-to-ankle (or
    hip-to-knee, if ankles weren't detected) region only. The torso,
    face, and background are left untouched — the perspective quad
    never reaches above the hip line."""
    lh, rh, la, ra = anchors.left_hip, anchors.right_hip, anchors.left_ankle, anchors.right_ankle

    leg_length = ((la[1] + ra[1]) / 2.0) - ((lh[1] + rh[1]) / 2.0)
    extend = max(leg_length, 1.0) * extend_below_ratio
    ext_la = (la[0], la[1] + extend)
    ext_ra = (ra[0], ra[1] + extend)

    hip_dx = rh[0] - lh[0]
    lh_w = (lh[0] - hip_dx * widen_ratio, lh[1])
    rh_w = (rh[0] + hip_dx * widen_ratio, rh[1])
    ankle_dx = ext_ra[0] - ext_la[0]
    la_w = (ext_la[0] - ankle_dx * widen_ratio, ext_la[1])
    ra_w = (ext_ra[0] + ankle_dx * widen_ratio, ext_ra[1])

    dst_pts = [lh_w, rh_w, ra_w, la_w]
    return _warp_and_composite(person_bgr, garment_rgba, dst_pts)


# ----------------------------------------------------------------------
# Earrings / small accessories — MediaPipe face-landmark compositing
# ----------------------------------------------------------------------
# IMPORTANT — landmark mapping caveat (per project spec §7):
# These indices refer to MediaPipe's 468-point canonical face mesh
# topology (the Face Landmarker task returns this same topology, plus
# 10 extra iris points appended at indices 468-477 when iris
# refinement is used — the base indices below are unaffected by that).
# Index 234 sits at the subject's RIGHT ear/cheekbone (tragion-
# adjacent) and 454 at the subject's LEFT ear/cheekbone, in the
# mirrored "selfie view" convention MediaPipe documents. These are the
# widely-published anchor points used across the MediaPipe ecosystem
# for ear-adjacent placement (there is no single dedicated "earlobe"
# landmark in this topology, so a nearby cheekbone/ear landmark plus a
# fixed downward offset is the standard approach for earring overlays).
#
# This mapping could NOT be visually re-verified against a live face
# inside this build environment (no network access to the model's
# host, and no sample face photo was available to run inference on).
# Before relying on this in production, run
# scripts/verify_face_landmarks.py against a real photo and confirm
# the printed marker lands on/near each ear — see that script's
# docstring. If a different mediapipe version numbers landmarks
# differently, update the two constants below (and this comment).
_RIGHT_EAR_LANDMARK_INDEX = 234
_LEFT_EAR_LANDMARK_INDEX = 454
# Small downward nudge (as a fraction of face width) from the
# cheekbone/ear landmark to the earlobe, where an earring actually
# hangs — earlobes sit visibly below this landmark.
_EARLOBE_VERTICAL_OFFSET_RATIO = 0.09

# Face Landmarker's one-time model download (~a few MB), analogous to
# rembg's u2netp model. Cached locally after the first successful
# download so subsequent try-ons make no network call at all. Override
# with FACE_LANDMARKER_MODEL_PATH if you'd rather ship the .task file
# yourself (e.g. an offline/air-gapped deployment).
_FACE_LANDMARKER_MODEL_URL = (
    "https://storage.googleapis.com/mediapipe-models/face_landmarker/"
    "face_landmarker/float16/latest/face_landmarker.task"
)
_FACE_LANDMARKER_CACHE_PATH = Path.home() / ".cache" / "snapretail" / "face_landmarker.task"


def _resolve_face_landmarker_model_path() -> Path:
    override = os.getenv("FACE_LANDMARKER_MODEL_PATH")
    if override:
        path = Path(override)
        if not path.exists():
            raise TryOnError(
                "Earring try-on isn't set up on this server yet (FACE_LANDMARKER_MODEL_PATH "
                "points to a file that doesn't exist)."
            )
        return path

    if _FACE_LANDMARKER_CACHE_PATH.exists():
        return _FACE_LANDMARKER_CACHE_PATH

    import requests

    logger.info("Downloading MediaPipe Face Landmarker model (first use, cached after)...")
    _FACE_LANDMARKER_CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
    try:
        resp = requests.get(_FACE_LANDMARKER_MODEL_URL, timeout=30)
        resp.raise_for_status()
        tmp_path = _FACE_LANDMARKER_CACHE_PATH.with_suffix(".task.tmp")
        tmp_path.write_bytes(resp.content)
        tmp_path.replace(_FACE_LANDMARKER_CACHE_PATH)
        logger.info("Face Landmarker model cached at %s", _FACE_LANDMARKER_CACHE_PATH)
    except Exception as exc:
        logger.exception("Could not download the Face Landmarker model")
        raise TryOnError(
            "Earring try-on needs a one-time setup download and this server couldn't "
            "reach it just now. Please try again once it has internet access, or ask an "
            "admin to set FACE_LANDMARKER_MODEL_PATH to a manually-provided model file."
        ) from exc

    return _FACE_LANDMARKER_CACHE_PATH


def _get_face_landmarker():
    global _face_landmarker
    if _face_landmarker is None:
        from mediapipe.tasks.python import BaseOptions
        from mediapipe.tasks.python import vision

        model_path = _resolve_face_landmarker_model_path()
        options = vision.FaceLandmarkerOptions(
            base_options=BaseOptions(model_asset_path=str(model_path)),
            running_mode=vision.RunningMode.IMAGE,
            num_faces=1,
            min_face_detection_confidence=0.5,
            min_face_presence_confidence=0.5,
        )
        _face_landmarker = vision.FaceLandmarker.create_from_options(options)
        logger.info("Face Landmarker ready.")
    return _face_landmarker


def detect_face_landmarks(person_bgr: np.ndarray) -> Optional[list]:
    """Runs MediaPipe Face Landmarker on the shopper's photo. Returns
    the list of landmarks (each with .x/.y in [0, 1], normalized) for
    the first detected face, or None if no face was found."""
    import mediapipe as mp

    landmarker = _get_face_landmarker()
    rgb = cv2.cvtColor(person_bgr, cv2.COLOR_BGR2RGB)
    mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)

    result = landmarker.detect(mp_image)
    if not result.face_landmarks:
        return None
    return result.face_landmarks[0]


def calculate_accessory_position(
    face_landmarks,
    accessory_width: int,
    accessory_height: int,
    image_width: int,
    image_height: int,
    side: str = "right",
) -> Optional[dict]:
    """Maps a detected ear landmark to a placement box for an earring
    accessory image.

    Converts the normalized landmark for the requested ear (`side` is
    "left" or "right", from the SHOPPER's own left/right) into pixel
    coordinates, scales the accessory relative to the detected face
    width (so a small phone photo and a high-res upload both get a
    proportionally-sized earring rather than a fixed pixel size), and
    returns a bounding box anchored at the earlobe. Returns None if the
    requested landmark is missing/out of range — the caller should
    treat that as "couldn't place this accessory" rather than guessing
    a position, exactly as the body-anchor lookups above do for
    clothing.

    Returns: {"x", "y", "width", "height"} in pixel coordinates, with
    the box already clamped to stay inside the image bounds.
    """
    if not face_landmarks:
        return None

    index = _LEFT_EAR_LANDMARK_INDEX if side == "left" else _RIGHT_EAR_LANDMARK_INDEX
    if index >= len(face_landmarks):
        return None
    ear_lm = face_landmarks[index]

    # A second landmark on the opposite side of the face gives us a
    # face-width reference to scale the accessory against, independent
    # of how far away the shopper is standing from the camera.
    other_index = _RIGHT_EAR_LANDMARK_INDEX if side == "left" else _LEFT_EAR_LANDMARK_INDEX
    other_lm = face_landmarks[other_index] if other_index < len(face_landmarks) else None

    ear_x = ear_lm.x * image_width
    ear_y = ear_lm.y * image_height

    if other_lm is not None:
        face_width_px = abs((ear_lm.x - other_lm.x) * image_width)
    else:
        face_width_px = image_width * 0.18  # crude fallback if the far side wasn't tracked

    if face_width_px < 1:
        return None

    # Nudge down from the cheekbone/ear landmark to roughly where an
    # earlobe hangs (see _EARLOBE_VERTICAL_OFFSET_RATIO comment above).
    ear_y += face_width_px * _EARLOBE_VERTICAL_OFFSET_RATIO

    # Scale the accessory relative to face width rather than using its
    # native pixel size, so product photos of any resolution look
    # proportionate on the shopper.
    target_width = max(1.0, face_width_px * 0.22)
    aspect = (accessory_height / accessory_width) if accessory_width else 1.0
    target_height = target_width * aspect

    x = ear_x - target_width / 2.0
    y = ear_y

    # Clamp fully inside the frame rather than letting the accessory
    # spill off-canvas (spec requirement: "Avoid placing earrings
    # outside the image").
    x = max(0.0, min(x, image_width - target_width))
    y = max(0.0, min(y, image_height - target_height))
    target_width = min(target_width, image_width)
    target_height = min(target_height, image_height)

    return {
        "x": int(round(x)),
        "y": int(round(y)),
        "width": int(round(target_width)),
        "height": int(round(target_height)),
    }


def composite_earrings_on_person(
    person_bgr: np.ndarray,
    earring_rgba: np.ndarray,
    face_landmarks,
) -> np.ndarray:
    """Composites the (transparency-preserved) earring cutout near both
    detected ears. Silently skips a side whose landmark wasn't usable;
    raises TryOnError only if NEITHER side could be placed."""
    h, w = person_bgr.shape[:2]
    x1, y1, x2, y2 = _garment_alpha_bbox(earring_rgba)
    crop = earring_rgba[y1:y2 + 1, x1:x2 + 1]
    ch, cw = crop.shape[:2]
    if ch < 2 or cw < 2:
        raise TryOnError("The product photo doesn't have enough detail for try-on.")

    out = person_bgr.copy()
    placed_any = False

    for side in ("left", "right"):
        box = calculate_accessory_position(face_landmarks, cw, ch, w, h, side=side)
        if box is None:
            continue

        resized = cv2.resize(crop, (max(1, box["width"]), max(1, box["height"])), interpolation=cv2.INTER_AREA)
        rx, ry, rw, rh = box["x"], box["y"], resized.shape[1], resized.shape[0]

        region = out[ry:ry + rh, rx:rx + rw]
        if region.shape[0] != rh or region.shape[1] != rw:
            continue  # would run off the edge after rounding; skip rather than crash

        resized_rgb = resized[:, :, :3].astype(np.float32)
        resized_alpha = (resized[:, :, 3].astype(np.float32) / 255.0)[:, :, None]
        blended = resized_rgb * resized_alpha + region.astype(np.float32) * (1.0 - resized_alpha)
        out[ry:ry + rh, rx:rx + rw] = np.clip(blended, 0, 255).astype(np.uint8)
        placed_any = True

    if not placed_any:
        raise TryOnError(
            "We couldn't clearly see your ears in that photo. Please make sure your face "
            "and ears are visible, facing the camera, and try again."
        )
    return out


def run_earring_tryon(person_bgr: np.ndarray, garment_bytes: bytes) -> np.ndarray:
    earring_rgba = get_garment_rgba(garment_bytes)
    landmarks = detect_face_landmarks(person_bgr)
    if landmarks is None:
        raise TryOnError(
            "We couldn't clearly see a face in that photo. Please make sure your face is "
            "fully visible, facing the camera, and try again."
        )
    return composite_earrings_on_person(person_bgr, earring_rgba, landmarks)


# ----------------------------------------------------------------------
# Category dispatch
# ----------------------------------------------------------------------
# Product `category` values used in this store's catalog (db/schema.sql
# / db/seed_products.sql): Dress, Shirt, Top, Bottom, Footwear,
# Accessory (sub_category "Earrings"). Matching is case-insensitive and
# also accepts a few common synonyms so this keeps working if an admin
# free-types a slightly different label in the product form.
_UPPER_BODY_CATEGORIES = {"shirt", "top", "blouse", "polo", "t-shirt", "tshirt", "sweater", "hoodie"}
_LOWER_BODY_CATEGORIES = {"bottom", "pants", "trousers", "chinos", "jeans", "shorts", "skirt"}
_ACCESSORY_SUB_CATEGORIES = {"earrings", "earring"}


def run_free_tryon(
    person_bgr: np.ndarray,
    garment_bytes: bytes,
    pose_detector,
    category: Optional[str] = None,
    sub_category: Optional[str] = None,
) -> np.ndarray:
    """End-to-end try-on, routed by category:

      - Accessory / Earrings -> face-landmark compositing (no pose
        model involved at all).
      - Bottom (pants)       -> hip-to-ankle pose warp.
      - Shirt / Top          -> shoulder-to-hip pose warp, NOT extended
                                 past the hips.
      - Dress                -> shoulder-to-hip pose warp, extended
                                 below the hips (original behavior).
      - anything else        -> falls back to the original full warp,
                                 so categories outside this upgrade's
                                 explicit scope (Footwear, an
                                 unrecognized/free-typed category, ...)
                                 behave exactly as before.

    Raises TryOnError with a shopper-safe message on any expected
    failure; never partially-fails silently."""
    cat_norm = (category or "").strip().lower()
    sub_norm = (sub_category or "").strip().lower()

    if sub_norm in _ACCESSORY_SUB_CATEGORIES or cat_norm == "accessory":
        return run_earring_tryon(person_bgr, garment_bytes)

    if cat_norm in _LOWER_BODY_CATEGORIES:
        anchors = get_lower_body_anchors(pose_detector, person_bgr)
        if anchors is None:
            raise TryOnError(
                "We couldn't clearly see your hips in that photo. Please make sure your "
                "lower body is visible, facing the camera, and try again."
            )
        garment_rgba = get_garment_rgba(garment_bytes)
        return composite_pants_on_person(person_bgr, garment_rgba, anchors)

    # Shirt/Top and Dress (and the unrecognized-category fallback) all
    # use the same shoulder/hip anchors; only how far the warp extends
    # below the hip differs.
    anchors = get_body_anchors(pose_detector, person_bgr)
    if anchors is None:
        raise TryOnError(
            "We couldn't clearly see your shoulders and hips in that photo. "
            "Please make sure your upper body is fully visible, facing the camera, and try again."
        )
    garment_rgba = get_garment_rgba(garment_bytes)

    if cat_norm in _UPPER_BODY_CATEGORIES:
        # Stops at the waist so a shirt/top doesn't drape like a dress
        # and the lower body is left untouched.
        return composite_garment_on_person(person_bgr, garment_rgba, anchors, extend_below_hip_ratio=0.06, widen_ratio=0.14)

    # Dress, and the generic/unknown-category fallback: original behavior.
    return composite_garment_on_person(person_bgr, garment_rgba, anchors, extend_below_hip_ratio=0.55, widen_ratio=0.16)
