/**
 * web/static/garment_ar.js
 *
 * NEW FILE — Step C of the Virtual Try-On upgrade (Live Smart Mirror
 * Preview).
 *
 * Builds a renderer function with the exact shape pose_tracker.js's
 * start() expects — `(ctx, landmarks, width, height) => void` — that
 * draws a selected 2D catalog garment image over the body instead of
 * the Step A skeleton. Reuses pose_tracker.js's SAME detection loop
 * and SAME already-loaded MediaPipe model instance; this file adds no
 * second model and no extra inference cost.
 *
 * SCOPE / HONESTY NOTE (matches the project's "do not overclaim"
 * requirement): this is a fast, torso-anchored geometric overlay for
 * an instant live preview — it scales and rotates the garment image
 * with the shoulder line and follows the shopper as they move, but it
 * does NOT perform per-limb occlusion (e.g. an arm crossed in front of
 * the torso will still show the garment drawn on top of it). Proper
 * occlusion needs a live person-segmentation model running every
 * frame, which is exactly the kind of always-on heavy inference this
 * project is deliberately avoiding on an Intel-only laptop (see
 * models/segmentation_detector.py — that model already exists, but
 * only runs against a single captured frame server-side, never in a
 * live client loop). The UI must label this "Live Preview", never as
 * a realistic AI-generated try-on — that is a separate, later
 * pretrained-model pipeline (Step D).
 *
 * Public API — attached to window.SnapRetailGarmentAR:
 *
 *   createRenderer(imageUrl) -> Promise<renderer>
 *     Loads the garment image once (cached per URL) and returns a
 *     renderer function ready to pass straight into
 *     window.SnapRetailPoseTracker.start(video, canvas, renderer).
 *     Fails soft: if the image can't load, resolves to a renderer
 *     that just clears the canvas every frame, so a caller never has
 *     to special-case a load failure.
 */

// Same MediaPipe BlazePose landmark indices pose_tracker.js uses
// (NOT the backend's COCO-17 indices — these are two independent
// systems by design, see pose_tracker.js's own comment on this).
const KP_LEFT_SHOULDER = 11;
const KP_RIGHT_SHOULDER = 12;
const KP_LEFT_HIP = 23;
const KP_RIGHT_HIP = 24;
const MIN_VISIBILITY = 0.5;

// Tuning constants for the torso-anchored overlay box. Deliberately
// simple/uniform across all garment categories for this fast preview
// — see the file docstring for why per-category anchoring (dresses vs
// pants, etc.) is left to the backend try-on pipelines instead.
const GARMENT_WIDTH_FACTOR = 1.65;   // wider than the shoulder line, for natural drape
const GARMENT_LENGTH_FACTOR = 2.05;  // extends from shoulders down past the hip line
const NECKLINE_LIFT_FACTOR = 0.12;   // nudges the anchor up a bit to cover the neckline
const OVERLAY_OPACITY = 0.94;

const _imageCache = new Map(); // url -> Promise<HTMLImageElement>

function loadImage(url) {
  if (_imageCache.has(url)) return _imageCache.get(url);
  const promise = new Promise((resolve, reject) => {
    const img = new Image();
    img.onload = () => resolve(img);
    img.onerror = () => reject(new Error(`Failed to load garment image: ${url}`));
    img.src = url;
  });
  _imageCache.set(url, promise);
  return promise;
}

function landmarkPoint(landmarks, index, width, height) {
  const p = landmarks[index];
  if (!p || (p.visibility ?? 1) < MIN_VISIBILITY) return null;
  return { x: p.x * width, y: p.y * height };
}

function buildGarmentRenderer(img) {
  const aspect = img.naturalWidth / img.naturalHeight || 1;

  return function renderGarment(ctx, landmarks, width, height) {
    ctx.clearRect(0, 0, width, height);
    if (!landmarks) return;

    const leftShoulder = landmarkPoint(landmarks, KP_LEFT_SHOULDER, width, height);
    const rightShoulder = landmarkPoint(landmarks, KP_RIGHT_SHOULDER, width, height);
    if (!leftShoulder || !rightShoulder) return; // need the shoulder line to anchor anything at all

    const leftHip = landmarkPoint(landmarks, KP_LEFT_HIP, width, height);
    const rightHip = landmarkPoint(landmarks, KP_RIGHT_HIP, width, height);

    const shoulderMid = {
      x: (leftShoulder.x + rightShoulder.x) / 2,
      y: (leftShoulder.y + rightShoulder.y) / 2,
    };
    const shoulderWidth = Math.hypot(rightShoulder.x - leftShoulder.x, rightShoulder.y - leftShoulder.y);
    if (shoulderWidth < 1) return; // degenerate frame, skip rather than draw a garbled overlay

    let torsoHeight;
    if (leftHip && rightHip) {
      const hipMid = { x: (leftHip.x + rightHip.x) / 2, y: (leftHip.y + rightHip.y) / 2 };
      torsoHeight = Math.hypot(hipMid.x - shoulderMid.x, hipMid.y - shoulderMid.y);
    } else {
      // Hips out of frame (shopper standing close to the camera) —
      // fall back to a fixed multiple of shoulder width so the
      // garment still renders something reasonable.
      torsoHeight = shoulderWidth * 1.35;
    }

    const rotationAngle = Math.atan2(
      rightShoulder.y - leftShoulder.y,
      rightShoulder.x - leftShoulder.x
    );

    const widthDriven = shoulderWidth * GARMENT_WIDTH_FACTOR;
    const lengthDriven = torsoHeight * GARMENT_LENGTH_FACTOR;
    // Use whichever constraint is smaller so the garment keeps its
    // own aspect ratio without ballooning past a sensible body-relative size.
    const finalWidth = Math.min(widthDriven, lengthDriven * aspect);
    const finalHeight = finalWidth / aspect;

    const anchorX = shoulderMid.x;
    const anchorY = shoulderMid.y - shoulderWidth * NECKLINE_LIFT_FACTOR;

    ctx.save();
    ctx.globalAlpha = OVERLAY_OPACITY;
    ctx.translate(anchorX, anchorY);
    ctx.rotate(rotationAngle);
    ctx.drawImage(img, -finalWidth / 2, -finalHeight * 0.08, finalWidth, finalHeight);
    ctx.restore();
  };
}

function clearingRenderer(ctx, landmarks, width, height) {
  ctx.clearRect(0, 0, width, height);
}

async function createRenderer(imageUrl) {
  try {
    const img = await loadImage(imageUrl);
    return buildGarmentRenderer(img);
  } catch (err) {
    console.warn(
      "[SnapRetail garment AR] Could not load the selected garment's image — live preview will stay empty.",
      err
    );
    return clearingRenderer;
  }
}

window.SnapRetailGarmentAR = { createRenderer };
