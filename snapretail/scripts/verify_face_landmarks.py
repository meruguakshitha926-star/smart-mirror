"""
scripts/verify_face_landmarks.py
One-off manual verification tool for the ear-landmark indices used by
ai/free_tryon.py's earring try-on (calculate_accessory_position).

WHY THIS EXISTS
----------------
ai/free_tryon.py assumes MediaPipe's canonical 468-point face mesh
indices 234 (right ear/cheekbone) and 454 (left ear/cheekbone) are
usable anchor points for earring placement. That assumption is
well-documented and widely used, but it was NOT possible to visually
confirm it inside the build/test sandbox this feature was implemented
in (no network route to the model's host, and no sample face photo was
available to run inference on). Run this script once, against a real
photo, before relying on earring try-on in production.

USAGE
-----
    python -m scripts.verify_face_landmarks path/to/a/face/photo.jpg

It will:
  1. Download the Face Landmarker model on first run (cached after —
     same one-time download ai/free_tryon.py does).
  2. Run face landmark detection on the given photo.
  3. Draw a marker on landmarks 234 and 454 (the assumed ear points)
     and save the annotated image next to the input as
     "<name>_landmarks_check.jpg".

Open the saved image and confirm the two markers land on/near the
subject's ears. If they don't, the installed mediapipe version numbers
landmarks differently than assumed — update
_RIGHT_EAR_LANDMARK_INDEX / _LEFT_EAR_LANDMARK_INDEX (and the comment
above them) in ai/free_tryon.py to match, then re-run this script to
confirm.
"""

from __future__ import annotations

import sys
from pathlib import Path

import cv2

from ai.free_tryon import (
    _LEFT_EAR_LANDMARK_INDEX,
    _RIGHT_EAR_LANDMARK_INDEX,
    detect_face_landmarks,
)


def main() -> int:
    if len(sys.argv) != 2:
        print("Usage: python -m scripts.verify_face_landmarks path/to/photo.jpg")
        return 1

    photo_path = Path(sys.argv[1])
    if not photo_path.exists():
        print(f"File not found: {photo_path}")
        return 1

    image = cv2.imread(str(photo_path))
    if image is None:
        print(f"Could not read image: {photo_path}")
        return 1

    print("Detecting face landmarks (downloads the model on first run)...")
    landmarks = detect_face_landmarks(image)
    if landmarks is None:
        print("No face detected in this photo. Try a clearer, front-facing photo.")
        return 1

    h, w = image.shape[:2]
    annotated = image.copy()

    for index, label, color in (
        (_RIGHT_EAR_LANDMARK_INDEX, "assumed RIGHT ear", (0, 0, 255)),
        (_LEFT_EAR_LANDMARK_INDEX, "assumed LEFT ear", (255, 0, 0)),
    ):
        if index >= len(landmarks):
            print(f"Landmark index {index} ({label}) is out of range for this model output.")
            continue
        lm = landmarks[index]
        x, y = int(lm.x * w), int(lm.y * h)
        cv2.circle(annotated, (x, y), 8, color, thickness=2)
        cv2.putText(annotated, label, (x + 12, y), cv2.FONT_HERSHEY_SIMPLEX, 0.5, color, 1, cv2.LINE_AA)
        print(f"{label}: landmark[{index}] -> pixel ({x}, {y})")

    out_path = photo_path.with_name(photo_path.stem + "_landmarks_check.jpg")
    cv2.imwrite(str(out_path), annotated)
    print(f"Saved annotated image to: {out_path}")
    print("Open it and confirm both markers land on/near the ears.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
