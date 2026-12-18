/**
 * web/static/pose_tracker.js
 *
 * NEW FILE (Step A) — extended in Step C to support a swappable
 * "renderer" callback, so a second feature (the live AR garment
 * preview in garment_ar.js) can reuse the exact same detection loop
 * and model instance instead of loading a second pose model.
 *
 * Real-time, client-side (in-browser) body pose tracking for the
 * existing customer "Strike a pose" camera view. This is deliberately
 * separate from, and does not change, the existing backend YOLO11-pose
 * model in models/pose_detector.py (that model stays exactly as-is and
 * keeps serving /analyze and /api/tryon).
 *
 * Why client-side: the existing camera flow only ever sends ONE frame
 * to the backend per capture (see app.js onCapture()). A live,
 * jitter-free skeleton that follows the shopper's movement in real
 * time needs a frame loop, and round-tripping every frame to the
 * Python backend over HTTP would be far too slow to feel "live" and
 * would load a CPU-only Intel Graphics laptop for no reason. Doing it
 * in the browser (WASM, no GPU/CUDA required) keeps this fast and
 * keeps the backend completely unchanged.
 *
 * Uses MediaPipe Tasks-Vision's PoseLandmarker, loaded from a CDN at
 * runtime (no new Python/npm dependency, nothing to add to
 * requirements-web.txt). Landmarks are exponentially smoothed frame-
 * to-frame to reduce jitter before being handed to whichever renderer
 * is active — this is the ONE smoothing pass shared by both the
 * skeleton overlay (Step A) and the garment AR overlay (Step C), so
 * jitter reduction only has to be tuned in one place.
 *
 * Public API — attached to window.SnapRetailPoseTracker so the
 * existing classic (non-module) app.js can call it without an
 * `import`:
 *
 *   start(videoEl, canvasEl, renderer?)
 *     Begins the live detect-and-draw loop. Safe to call again while
 *     already running (e.g. camera restarted, or a different garment
 *     selected) — always resets first. `renderer` is an optional
 *     function `(ctx, landmarks, width, height) => void` called once
 *     per frame with the SMOOTHED landmarks (or `null` on a frame
 *     where no person was detected, so the renderer can clear/hide
 *     its drawing). Omit it to get the built-in skeleton renderer
 *     (Step A's original behavior — main camera view). Returns a
 *     Promise that resolves once started (or once it has given up
 *     after a load failure — it never throws).
 *
 *   stop()
 *     Stops the loop and clears the overlay canvas. Safe to call even
 *     if start() was never called or already stopped.
 *
 * Fails soft everywhere: if the model can't load (first run with no
 * internet, browser without WASM/WebGL support, etc.) this logs a
 * warning and simply leaves the overlay empty. It never throws into
 * caller code and never blocks the existing capture/analyze flow —
 * matching this project's existing "AI service failure must not break
 * the app" convention (see FRIENDLY_SERVER_ERROR patterns in
 * web/main.py).
 */

import { FilesetResolver, PoseLandmarker } from "https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@0.10.14";

// Lightweight ("lite") BlazePose model — smallest/fastest of the three
// MediaPipe pose model tiers, chosen specifically for CPU-only laptops
// with no dedicated GPU (matches this project's target hardware).
const WASM_BASE_URL = "https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@0.10.14/wasm";
const MODEL_URL =
  "https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_lite/float16/1/pose_landmarker_lite.task";

// BlazePose's 33 landmarks, indices for the subset we draw: shoulders,
// elbows, wrists, hips, knees, ankles. (Indices 11–16 = arms/shoulders,
// 23–28 = hips/legs — same landmarks Phase 2's measurement engine will
// read from, so this doubles as a visual check of what that phase will
// see.)
const POSE_CONNECTIONS = [
  [11, 12], // shoulder line
  [11, 13], [13, 15], // left arm
  [12, 14], [14, 16], // right arm
  [11, 23], [12, 24], [23, 24], // torso
  [23, 25], [25, 27], // left leg
  [24, 26], [26, 28], // right leg
];
const KEY_POINT_INDICES = [11, 12, 13, 14, 15, 16, 23, 24, 25, 26, 27, 28];
const VISIBILITY_THRESHOLD = 0.5;

// Exponential smoothing factor for jitter reduction. 0 = no smoothing
// (raw, jittery), closer to 1 = smoother but more lag. 0.4 is a
// reasonable middle ground for a live preview.
const SMOOTHING = 0.4;

let landmarker = null;
let loadingPromise = null;
let rafId = null;
let running = false;
let currentVideo = null;
let currentCanvas = null;
let currentRenderer = null;
let smoothedLandmarks = null;

async function ensureLandmarker() {
  if (landmarker) return landmarker;
  if (!loadingPromise) {
    loadingPromise = (async () => {
      const vision = await FilesetResolver.forVisionTasks(WASM_BASE_URL);
      landmarker = await PoseLandmarker.createFromOptions(vision, {
        baseOptions: { modelAssetPath: MODEL_URL, delegate: "CPU" },
        runningMode: "VIDEO",
        numPoses: 1,
      });
      return landmarker;
    })().catch((err) => {
      console.warn(
        "[SnapRetail pose tracker] Live skeleton model failed to load — " +
          "the overlay will stay empty, but the rest of the app is unaffected.",
        err
      );
      loadingPromise = null;
      landmarker = null;
      return null;
    });
  }
  return loadingPromise;
}

function smoothLandmarks(raw) {
  if (!smoothedLandmarks || smoothedLandmarks.length !== raw.length) {
    smoothedLandmarks = raw.map((p) => ({ ...p }));
    return smoothedLandmarks;
  }
  for (let i = 0; i < raw.length; i++) {
    smoothedLandmarks[i].x = smoothedLandmarks[i].x * SMOOTHING + raw[i].x * (1 - SMOOTHING);
    smoothedLandmarks[i].y = smoothedLandmarks[i].y * SMOOTHING + raw[i].y * (1 - SMOOTHING);
    smoothedLandmarks[i].visibility = raw[i].visibility;
  }
  return smoothedLandmarks;
}

function defaultSkeletonRenderer(ctx, landmarks, width, height) {
  ctx.clearRect(0, 0, width, height);
  if (!landmarks) return;

  ctx.lineWidth = Math.max(2, width * 0.006);
  ctx.strokeStyle = "rgba(224, 181, 121, 0.9)"; // SnapRetail brass accent (--brass-bright)
  ctx.lineCap = "round";

  for (const [a, b] of POSE_CONNECTIONS) {
    const pa = landmarks[a];
    const pb = landmarks[b];
    if (!pa || !pb) continue;
    if ((pa.visibility ?? 1) < VISIBILITY_THRESHOLD || (pb.visibility ?? 1) < VISIBILITY_THRESHOLD) continue;
    ctx.beginPath();
    ctx.moveTo(pa.x * width, pa.y * height);
    ctx.lineTo(pb.x * width, pb.y * height);
    ctx.stroke();
  }

  ctx.fillStyle = "rgba(255, 255, 255, 0.95)";
  const dotRadius = Math.max(2, width * 0.005);
  for (const idx of KEY_POINT_INDICES) {
    const p = landmarks[idx];
    if (!p || (p.visibility ?? 1) < VISIBILITY_THRESHOLD) continue;
    ctx.beginPath();
    ctx.arc(p.x * width, p.y * height, dotRadius, 0, Math.PI * 2);
    ctx.fill();
  }
}

function syncCanvasSize() {
  if (!currentVideo || !currentCanvas) return;
  const w = currentVideo.videoWidth;
  const h = currentVideo.videoHeight;
  if (w && h && (currentCanvas.width !== w || currentCanvas.height !== h)) {
    currentCanvas.width = w;
    currentCanvas.height = h;
  }
}

function loop() {
  if (!running || !currentVideo || !currentCanvas || !landmarker) return;

  if (currentVideo.readyState < 2) {
    rafId = requestAnimationFrame(loop);
    return;
  }
  syncCanvasSize();

  let result;
  try {
    result = landmarker.detectForVideo(currentVideo, performance.now());
  } catch (err) {
    console.warn("[SnapRetail pose tracker] Skipped one frame after a detection error.", err);
    rafId = requestAnimationFrame(loop);
    return;
  }

  const ctx = currentCanvas.getContext("2d");
  const renderer = currentRenderer || defaultSkeletonRenderer;
  if (result && result.landmarks && result.landmarks.length > 0) {
    const smoothed = smoothLandmarks(result.landmarks[0]);
    renderer(ctx, smoothed, currentCanvas.width, currentCanvas.height);
  } else {
    renderer(ctx, null, currentCanvas.width, currentCanvas.height);
  }

  rafId = requestAnimationFrame(loop);
}

/** Starts (or restarts) the live loop for the given video/canvas pair.
 * `renderer(ctx, landmarks, width, height)` is optional — omit it for
 * the built-in skeleton overlay (Step A). */
async function start(videoEl, canvasEl, renderer) {
  stop(); // always begin from a clean state

  currentVideo = videoEl;
  currentCanvas = canvasEl;
  currentRenderer = renderer || defaultSkeletonRenderer;
  smoothedLandmarks = null;

  const model = await ensureLandmarker();
  if (!model) return; // load failed — overlay just stays empty, nothing else breaks

  // The caller may have already stopped tracking (e.g. hit "Stop
  // Camera") while the model was still loading — don't resurrect it.
  if (currentVideo !== videoEl || currentCanvas !== canvasEl) return;

  syncCanvasSize();
  videoEl.addEventListener("loadedmetadata", syncCanvasSize);

  running = true;
  rafId = requestAnimationFrame(loop);
}

/** Stops any running loop and clears the overlay. Idempotent. */
function stop() {
  running = false;
  if (rafId) {
    cancelAnimationFrame(rafId);
    rafId = null;
  }
  if (currentCanvas) {
    const ctx = currentCanvas.getContext("2d");
    if (ctx) ctx.clearRect(0, 0, currentCanvas.width, currentCanvas.height);
  }
  currentVideo = null;
  currentCanvas = null;
  currentRenderer = null;
  smoothedLandmarks = null;
}

window.SnapRetailPoseTracker = { start, stop };
