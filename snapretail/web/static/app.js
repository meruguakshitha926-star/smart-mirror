"use strict";

// ======================================================================
// Small helpers
// ======================================================================
const $ = (id) => document.getElementById(id);
const PLACEHOLDER_IMG = "/assets/placeholder-product.svg";

function onImgError(img) {
  img.onerror = null;
  img.src = PLACEHOLDER_IMG;
}

async function api(path, opts = {}) {
  const res = await fetch(path, { credentials: "same-origin", ...opts });
  let data = null;
  try { data = await res.json(); } catch (_) { /* non-JSON response (e.g. file) */ }
  return { ok: res.ok, status: res.status, data };
}

function money(n) {
  const v = typeof n === "number" ? n : parseFloat(n) || 0;
  return "₹" + v.toLocaleString("en-IN", { maximumFractionDigits: 0 });
}

// ======================================================================
// View router
// ======================================================================
const views = Array.from(document.querySelectorAll("[data-view]"));

const ADMIN_VIEWS = new Set(["admin-login", "admin-dashboard", "designer-login", "designer-dashboard"]);
const CUSTOMER_VIEWS = new Set([
  "landing", "customer-login", "camera", "results", "tryon-studio", "cart", "checkout", "order-success",
]);
const FLOW_STEP_BY_VIEW = {
  landing: "welcome",
  "customer-login": "welcome",
  camera: "capture",
  results: "discover",
  "tryon-studio": "tryon",
  cart: "cart",
  checkout: "checkout",
  "order-success": "success",
};
const FLOW_STEP_ORDER = ["welcome", "capture", "analyse", "discover", "tryon", "cart", "checkout"];

function updateFlowStepper(viewName) {
  const stepper = $("flowStepper");
  if (!stepper) return;
  const active = FLOW_STEP_BY_VIEW[viewName] || "";
  const activeIdx = FLOW_STEP_ORDER.indexOf(active);
  stepper.querySelectorAll("[data-flow-step]").forEach((el) => {
    const step = el.dataset.flowStep;
    const stepIdx = FLOW_STEP_ORDER.indexOf(step);
    el.classList.toggle("is-active", step === active);
    el.classList.toggle("is-done", activeIdx > -1 && stepIdx > -1 && stepIdx < activeIdx);
  });
}

function showView(name) {
  views.forEach((v) => { v.hidden = v.dataset.view !== name; });
  document.body.classList.toggle("theme-admin", ADMIN_VIEWS.has(name));
  document.body.classList.toggle("theme-customer", CUSTOMER_VIEWS.has(name));
  document.body.dataset.activeView = name;
  const stepper = $("flowStepper");
  const chrome = $("customerChrome");
  if (stepper) stepper.hidden = !CUSTOMER_VIEWS.has(name) || name === "landing";
  if (chrome) chrome.hidden = !CUSTOMER_VIEWS.has(name) || name === "landing" || ADMIN_VIEWS.has(name);
  updateFlowStepper(name);
  window.scrollTo(0, 0);
}

document.addEventListener("click", (e) => {
  const navBtn = e.target.closest("[data-nav]");
  if (!navBtn) return;
  const target = navBtn.dataset.nav;
  if (target === "camera") {
    resetCameraView();
  }
  showView(target);
});

// ======================================================================
// Landing: route Customer/Admin login through an existing-session check
// ======================================================================
document.querySelector('[data-nav="customer-login"]').addEventListener("click", async (e) => {
  const { ok, data } = await api("/api/customer/me");
  if (ok && data && data.ok) {
    currentCustomer = data.customer;
    e.stopImmediatePropagation();
    resetCameraView();
    showView("camera");
  }
});

document.querySelector('[data-nav="admin-login"]').addEventListener("click", async (e) => {
  const { ok, data } = await api("/api/admin/me");
  if (ok && data && data.ok) {
    e.stopImmediatePropagation();
    showView("admin-dashboard");
    loadAdminDashboard();
  }
});

document.querySelector('[data-nav="designer-login"]').addEventListener("click", async (e) => {
  const { ok, data } = await api("/api/designer/me");
  if (ok && data && data.ok) {
    e.stopImmediatePropagation();
    showView("designer-dashboard");
    loadDesignerOrders();
  }
});

// ======================================================================
// Customer profile form
// ======================================================================
let currentCustomer = null;

const customerForm = $("customerForm");
customerForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  clearFieldErrors(["custName", "custAge", "custGender"]);
  hideStatus($("customerFormStatus"));

  const name = $("custName").value.trim();
  const ageRaw = $("custAge").value;
  const gender = $("custGender").value;

  let valid = true;
  if (!name) { setFieldError("custName", "Name is required."); valid = false; }
  const age = parseInt(ageRaw, 10);
  if (!ageRaw || Number.isNaN(age) || age < 5 || age > 120) {
    setFieldError("custAge", "Enter a valid age between 5 and 120.");
    valid = false;
  }
  if (!gender) { setFieldError("custGender", "Please select a gender."); valid = false; }
  if (!valid) return;

  const btn = $("customerContinueBtn");
  btn.disabled = true;
  btn.textContent = "Please wait…";

  const { ok, data } = await api("/api/customer/profile", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name, age, gender }),
  });

  btn.disabled = false;
  btn.textContent = "Continue →";

  if (!ok || !data || !data.ok) {
    showStatus($("customerFormStatus"), (data && data.detail) || "Something went wrong. Please try again.");
    return;
  }

  currentCustomer = data.customer;
  resetCameraView();
  showView("camera");
});

function setFieldError(fieldId, message) {
  const el = $("err-" + fieldId);
  if (el) el.textContent = message;
  const input = $(fieldId);
  if (input) input.style.borderColor = "var(--error)";
}
function clearFieldErrors(fieldIds) {
  fieldIds.forEach((id) => {
    const el = $("err-" + id);
    if (el) el.textContent = "";
    const input = $(id);
    if (input) input.style.borderColor = "";
  });
}
function showStatus(el, message, success = false) {
  el.textContent = message;
  el.hidden = false;
  el.classList.toggle("success", success);
}
function hideStatus(el) { el.hidden = true; }

// ======================================================================
// Camera lifecycle (capture -> /analyze)
// ======================================================================
const els = {
  video: $("video"),
  canvas: $("captureCanvas"),
  poseOverlay: $("poseOverlayCanvas"),
  placeholder: $("mirrorPlaceholder"),
  capturedPreview: $("capturedPreview"),
  liveDot: $("liveDot"),
  startBtn: $("startBtn"),
  stopBtn: $("stopBtn"),
  captureBtn: $("captureBtn"),
  retakeBtn: $("retakeBtn"),
  statusMessage: $("statusMessage"),
  detectionCard: $("detectionCard"),
  skinSwatch: $("skinSwatch"),
  garmentSwatch: $("garmentSwatch"),
  clothingType: $("clothingType"),
  recommendBtn: $("recommendBtn"),
};

let mediaStream = null;
let capturedBlob = null;
let tryonPhotoBlob = null; // photo currently shown in the try-on modal, shared with size recommendation

const MSG = {
  cameraDenied: "Please allow camera access to use SnapRetail.",
  serverError: "Unable to connect to the AI service. Please try again.",
  recommendFailed: "We couldn't generate recommendations right now. Please try again.",
  invalidImage: "Please make sure a person is clearly visible.",
  noCameraDevice: "No camera was found on this device.",
};

function showCamStatus(text, kind = "error") {
  els.statusMessage.textContent = text;
  els.statusMessage.classList.toggle("info", kind === "info");
  els.statusMessage.hidden = false;
}
function hideCamStatus() { els.statusMessage.hidden = true; }

function resetCameraView() {
  const greetingEl = $("cameraGreeting");
  if (currentCustomer) {
    greetingEl.textContent = `Hi ${currentCustomer.name}! Capture a photo so we can find styles that suit you.`;
  }
  onRetake();
}

async function startCamera() {
  hideCamStatus();
  els.startBtn.disabled = true;

  if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
    showCamStatus(MSG.noCameraDevice);
    els.startBtn.disabled = false;
    return;
  }

  try {
    mediaStream = await navigator.mediaDevices.getUserMedia({
      video: { facingMode: "user", width: { ideal: 1280 }, height: { ideal: 960 } },
      audio: false,
    });
    els.video.srcObject = mediaStream;
    els.placeholder.hidden = true;
    els.video.hidden = false;
    els.liveDot.hidden = false;
    els.stopBtn.disabled = false;
    els.captureBtn.disabled = false;

    // Live body-tracking skeleton preview (client-side only, new in
    // this step). Optional-chained: if the tracker module hasn't
    // loaded for any reason, the camera flow works exactly as before.
    window.SnapRetailPoseTracker?.start(els.video, els.poseOverlay);
  } catch (err) {
    showCamStatus(MSG.cameraDenied);
    els.startBtn.disabled = false;
    return;
  }
  els.startBtn.disabled = true;
}

function stopCamera() {
  window.SnapRetailPoseTracker?.stop();
  if (mediaStream) {
    mediaStream.getTracks().forEach((t) => t.stop());
    mediaStream = null;
  }
  els.video.hidden = true;
  els.liveDot.hidden = true;
  els.placeholder.hidden = false;
  els.startBtn.disabled = false;
  els.stopBtn.disabled = true;
  els.captureBtn.disabled = true;
}

async function onCapture() {
  if (!mediaStream) return;
  hideCamStatus();
  els.captureBtn.disabled = true;

  const video = els.video;
  const canvas = els.canvas;
  canvas.width = video.videoWidth;
  canvas.height = video.videoHeight;
  const ctx = canvas.getContext("2d");
  ctx.translate(canvas.width, 0);
  ctx.scale(-1, 1);
  ctx.drawImage(video, 0, 0, canvas.width, canvas.height);

  canvas.toBlob(async (blob) => {
    if (!blob) {
      showCamStatus(MSG.serverError);
      els.captureBtn.disabled = false;
      return;
    }
    capturedBlob = blob;
    els.capturedPreview.src = URL.createObjectURL(blob);
    els.capturedPreview.hidden = false;
    els.video.hidden = true;
    els.retakeBtn.hidden = false;
    els.captureBtn.hidden = true;
    els.stopBtn.disabled = true;
    stopCamera();
    els.retakeBtn.hidden = false;

    await analyzeCapture(blob);
  }, "image/jpeg", 0.9);
}

function onRetake() {
  capturedBlob = null;
  els.capturedPreview.hidden = true;
  els.capturedPreview.src = "";
  els.retakeBtn.hidden = true;
  els.captureBtn.hidden = false;
  els.captureBtn.disabled = true;
  els.detectionCard.hidden = true;
  els.recommendBtn.disabled = true;
  hideCamStatus();
  stopCamera();
}

async function analyzeCapture(blob) {
  showCamStatus("Analyzing your photo…", "info");
  try {
    const form = new FormData();
    form.append("file", blob, "capture.jpg");
    const { ok, data } = await api("/analyze", { method: "POST", body: form });

    if (!ok || !data || !data.ok) {
      showCamStatus((data && data.message) || MSG.invalidImage);
      els.captureBtn.disabled = false;
      return;
    }

    hideCamStatus();
    els.skinSwatch.style.background = data.skin_tone || "var(--panel-raised)";
    els.garmentSwatch.style.background = data.garment_color || "var(--panel-raised)";
    els.clothingType.textContent = data.clothing_type || "Unknown";
    els.detectionCard.hidden = false;
    els.recommendBtn.disabled = false;
    if (data.message) showCamStatus(data.message, "info");
  } catch (err) {
    showCamStatus(MSG.serverError);
    els.captureBtn.disabled = false;
  }
}

els.startBtn.addEventListener("click", startCamera);
els.stopBtn.addEventListener("click", stopCamera);
els.captureBtn.addEventListener("click", onCapture);
els.retakeBtn.addEventListener("click", onRetake);
els.recommendBtn.addEventListener("click", onGetRecommendations);

window.addEventListener("beforeunload", () => {
  if (mediaStream) mediaStream.getTracks().forEach((t) => t.stop());
});

// ======================================================================
// Recommendations -> /recommend -> results view
// ======================================================================
let lastRecommendationId = null;

async function onGetRecommendations() {
  if (!capturedBlob) return;

  showView("results");
  refreshCartCount();
  $("resultsLoading").hidden = false;
  $("resultsError").hidden = true;
  $("resultsContent").hidden = true;

  try {
    const form = new FormData();
    form.append("file", capturedBlob, "capture.jpg");
    const { ok, data } = await api("/recommend", { method: "POST", body: form });

    $("resultsLoading").hidden = true;

    if (!ok || !data || !data.ok) {
      $("resultsError").hidden = false;
      $("resultsErrorText").textContent = (data && data.message) || MSG.recommendFailed;
      return;
    }

    renderResults(data);
    $("resultsContent").hidden = false;
  } catch (err) {
    $("resultsLoading").hidden = true;
    $("resultsError").hidden = false;
    $("resultsErrorText").textContent = MSG.serverError;
  }
}

function renderResults(data) {
  lastRecommendationId = data.recommendation_id;
  $("greetingText").textContent = data.greeting || `Hi ${data.customer.name} 👋`;

  const chipRow = $("profileChipRow");
  chipRow.innerHTML = "";
  const chips = [
    { label: `Skin Tone`, dot: data.skin_tone },
    { label: `Current Color: ${data.clothing_type || "Outfit"}`, dot: data.garment_color },
    { label: `Gender: ${data.customer.gender}` },
  ];
  chips.forEach((c) => {
    const span = document.createElement("span");
    span.className = "profile-chip";
    if (c.dot) {
      const dot = document.createElement("span");
      dot.className = "chip-dot";
      dot.style.background = c.dot;
      span.appendChild(dot);
    }
    span.appendChild(document.createTextNode(c.label));
    chipRow.appendChild(span);
  });

  fillPillList($("colorList"), data.recommended_colors);
  $("colorsSection").hidden = !(data.recommended_colors && data.recommended_colors.length);

  fillList($("outfitList"), data.outfit_ideas, (text) => {
    const li = document.createElement("li"); li.textContent = text; return li;
  });
  $("outfitSection").hidden = !(data.outfit_ideas && data.outfit_ideas.length);

  fillList($("tipList"), data.styling_tips, (text) => {
    const li = document.createElement("li"); li.textContent = text; return li;
  });

  renderProductGrid(data.recommended_products || []);

  const look = data.complete_the_look || { items: [], total_price: 0 };
  $("lookSection").hidden = !(look.items && look.items.length > 1);
  renderLook(look);
  loadCustomerCustomOrders();
}

const CUSTOM_ORDER_STATUS_LABELS = {
  pending: "Awaiting assignment",
  assigned: "Assigned",
  in_progress: "In progress",
  submitted: "Awaiting admin review",
  revision_requested: "Revision requested",
  approved: "Approved",
};

function customOrderStatusLabel(status) {
  return CUSTOM_ORDER_STATUS_LABELS[status] || status;
}

// ----------------------------------------------------------------------
// Design Your Outfit: Generate (NVIDIA Sana) -> preview -> try-on
// (existing IDM-VTON provider, using the camera photo) -> Send to Designer.
// Nothing is saved until Send to Designer.
// ----------------------------------------------------------------------
const outfitDraft = { garmentBlob: null, tryonBlob: null, prompt: "", photoBlob: null, busy: false };
const outfitEls = {
  form: $("customOrderForm"), submit: $("customOrderSubmitBtn"), status: $("customOrderStatus"),
  panel: $("outfitPreview"), garmentImg: $("outfitGarmentImg"), tryonFig: $("outfitTryonFig"),
  tryonImg: $("outfitTryonImg"), note: $("outfitPreviewNote"), pStatus: $("outfitPreviewStatus"),
  tryonBtn: $("outfitTryonBtn"), regenBtn: $("outfitRegenBtn"), retryBtn: $("outfitRetryTryonBtn"),
  continueBtn: $("outfitContinueBtn"), sendBtn: $("outfitSendBtn"), sendSkipBtn: $("outfitSendSkipBtn"),
  fileInput: $("outfitTryonFileInput"),
};

function outfitResetDraft() {
  [outfitEls.garmentImg, outfitEls.tryonImg].forEach((img) => {
    if (img.src.startsWith("blob:")) URL.revokeObjectURL(img.src);
    img.removeAttribute("src");
  });
  Object.assign(outfitDraft, { garmentBlob: null, tryonBlob: null, prompt: "", photoBlob: null, busy: false });
  outfitEls.panel.hidden = true;
  outfitEls.tryonFig.hidden = true;
  hideStatus(outfitEls.pStatus);
  outfitShowStage("preview");
}

// stage: "preview" (just generated) | "tryon-done" | "ready" (about to send)
function outfitShowStage(stage, opts = {}) {
  const e = outfitEls;
  e.tryonBtn.hidden = stage !== "preview";
  e.regenBtn.hidden = stage === "ready";
  e.retryBtn.hidden = stage !== "tryon-done";
  e.continueBtn.hidden = stage !== "tryon-done";
  e.sendBtn.hidden = stage !== "ready";
  e.sendSkipBtn.hidden = !(stage === "preview" && opts.tryonFailed);
}

function outfitSetBusy(busy) {
  outfitDraft.busy = busy;
  outfitEls.panel.querySelectorAll("button").forEach((btn) => { btn.disabled = busy; });
  outfitEls.submit.disabled = busy;
}

async function dataUrlToBlob(url) {
  return (await fetch(url)).blob();
}

function outfitTextFields() {
  const fd = new FormData();
  ["outfit_type", "color", "fabric", "style", "stones", "embroidery", "notes"].forEach((name) => {
    fd.append(name, outfitEls.form.elements[name].value);
  });
  return fd;
}

// Any edit to the form invalidates the generated preview (it no longer matches the inputs).
outfitEls.form.addEventListener("input", (event) => {
  if (!outfitEls.panel.hidden && !outfitDraft.busy && event.target.name !== "reference_images") outfitResetDraft();
});

async function outfitGenerate() {
  const files = outfitEls.form.elements.reference_images.files;
  if (files.length > 5) {
    showStatus(outfitEls.status, "Please choose no more than 5 reference images.");
    return;
  }
  if (!outfitEls.form.checkValidity()) {
    outfitEls.form.reportValidity();
    return;
  }
  outfitResetDraft();
  outfitDraft.busy = true;
  outfitEls.submit.disabled = true;
  outfitEls.submit.textContent = "Generating…";
  showStatus(outfitEls.status, "Creating your outfit. This can take up to a minute…", true);
  try {
    const { ok, data } = await api("/api/custom-orders/generate", { method: "POST", body: outfitTextFields() });
    if (!ok || !data || !data.ok) {
      const detail = data && data.detail;
      showStatus(outfitEls.status, (data && data.message) || (typeof detail === "string" ? detail : "Please review the required design details and try again."));
      return;
    }
    outfitDraft.garmentBlob = await dataUrlToBlob(data.image_url);
    outfitDraft.prompt = data.prompt || "";
    outfitEls.garmentImg.src = URL.createObjectURL(outfitDraft.garmentBlob);
    outfitEls.note.textContent = files.length
      ? "Your reference images will be sent to the designer. The AI generator uses your written details only."
      : "";
    outfitEls.panel.hidden = false;
    outfitShowStage("preview");
    hideStatus(outfitEls.status);
    outfitEls.panel.scrollIntoView({ behavior: "smooth", block: "nearest" });
  } catch (error) {
    showStatus(outfitEls.status, MSG.serverError);
  } finally {
    outfitDraft.busy = false;
    outfitEls.submit.disabled = false;
    outfitEls.submit.textContent = "Generate My Outfit";
  }
}

async function outfitTryOn() {
  // Existing camera experience: reuse the photo captured on the camera-first screen.
  const photo = outfitDraft.photoBlob || capturedBlob;
  if (!photo) {
    showStatus(outfitEls.pStatus, "No camera photo found. Choose a photo to try the outfit on.");
    outfitEls.fileInput.click();
    return;
  }
  outfitDraft.photoBlob = photo;
  outfitSetBusy(true);
  showStatus(outfitEls.pStatus, "Creating your try-on. This can take up to a minute…", true);
  try {
    const fd = new FormData();
    fd.append("file", photo, "capture.jpg");
    fd.append("garment", outfitDraft.garmentBlob, "garment.jpg");
    ["outfit_type", "fabric", "style"].forEach((name) => fd.append(name, outfitEls.form.elements[name].value));
    const { ok, data } = await api("/api/custom-orders/tryon", { method: "POST", body: fd });
    if (!ok || !data || !data.ok) {
      showStatus(outfitEls.pStatus, (data && data.message) || "Try-on isn't available right now.");
      outfitShowStage("preview", { tryonFailed: true });
      return;
    }
    outfitDraft.tryonBlob = await dataUrlToBlob(data.image_url);
    if (outfitEls.tryonImg.src.startsWith("blob:")) URL.revokeObjectURL(outfitEls.tryonImg.src);
    outfitEls.tryonImg.src = URL.createObjectURL(outfitDraft.tryonBlob);
    outfitEls.tryonFig.hidden = false;
    if (data.note) showStatus(outfitEls.pStatus, data.note, true); else hideStatus(outfitEls.pStatus);
    outfitShowStage("tryon-done");
  } catch (error) {
    showStatus(outfitEls.pStatus, MSG.serverError);
    outfitShowStage("preview", { tryonFailed: true });
  } finally {
    outfitSetBusy(false);
  }
}

async function outfitSend(withTryon) {
  outfitSetBusy(true);
  showStatus(outfitEls.pStatus, "Sending to your designer…", true);
  try {
    const fd = new FormData(outfitEls.form); // text fields + up to 5 reference images
    fd.append("generated_garment", outfitDraft.garmentBlob, "generated.jpg");
    if (withTryon && outfitDraft.tryonBlob) fd.append("tryon_result", outfitDraft.tryonBlob, "tryon.jpg");
    fd.append("generation_prompt", outfitDraft.prompt);
    const { ok, data } = await api("/api/custom-orders", { method: "POST", body: fd });
    if (!ok || !data || !data.ok) {
      const detail = data && data.detail;
      showStatus(outfitEls.pStatus, typeof detail === "string" ? detail : "We couldn't send your request. Please try again.");
      return;
    }
    outfitEls.form.reset();
    outfitResetDraft();
    showStatus(outfitEls.status, `Request #${data.order.id} sent to our designer. We'll share the design once it's ready.`, true);
    await loadCustomerCustomOrders();
  } catch (error) {
    showStatus(outfitEls.pStatus, MSG.serverError);
  } finally {
    outfitSetBusy(false);
  }
}

outfitEls.form.addEventListener("submit", (event) => { event.preventDefault(); if (!outfitDraft.busy) outfitGenerate(); });
outfitEls.regenBtn.addEventListener("click", () => { if (!outfitDraft.busy) outfitGenerate(); });
outfitEls.tryonBtn.addEventListener("click", outfitTryOn);
outfitEls.retryBtn.addEventListener("click", outfitTryOn);
outfitEls.continueBtn.addEventListener("click", () => { hideStatus(outfitEls.pStatus); outfitShowStage("ready"); });
outfitEls.sendBtn.addEventListener("click", () => outfitSend(true));
outfitEls.sendSkipBtn.addEventListener("click", () => outfitSend(false));
outfitEls.fileInput.addEventListener("change", () => {
  const file = outfitEls.fileInput.files[0];
  outfitEls.fileInput.value = "";
  if (!file) return;
  if (!["image/jpeg", "image/png", "image/webp"].includes(file.type) || file.size > 5 * 1024 * 1024) {
    showStatus(outfitEls.pStatus, "Please choose a JPG, PNG or WEBP photo under 5MB.");
    return;
  }
  outfitDraft.photoBlob = file;
  outfitTryOn();
});

async function loadCustomerCustomOrders() {
  const container = $("customerDesignOrders");
  try {
    const { ok, data } = await api("/api/customer/custom-orders");
    if (!ok || !data || !data.ok) {
      container.innerHTML = `<p class="admin-hint">Your submitted design requests will appear here.</p>`;
      return;
    }
    if (!data.orders.length) {
      container.innerHTML = "";
      return;
    }
    container.innerHTML = `
      <div class="customer-design-orders-heading">
        <h3>Your Design Requests</h3>
        <button class="btn btn-ghost btn-sm" type="button" data-customer-orders-refresh>Refresh status</button>
      </div>
      <div class="customer-order-list">${data.orders.map((order) => `
        <article class="customer-order-row">
          <div><strong>Request #${order.id} · ${escapeHtml(order.outfit_type)}</strong>
            <span>${escapeHtml(order.style)} · ${escapeHtml(order.fabric)} · ${escapeHtml(order.color)}</span></div>
          <span class="status-pill order-${escapeHtml(order.status)}">${escapeHtml(customOrderStatusLabel(order.status))}</span>
          ${order.design_image ? `<a href="${escapeHtml(order.design_image)}" target="_blank" rel="noopener">View design</a>` : ""}
          ${order.admin_feedback ? `<p>${escapeHtml(order.admin_feedback)}</p>` : ""}
        </article>`).join("")}
      </div>`;
  } catch (error) {
    container.innerHTML = `<p class="admin-hint">Could not load your design requests. Refresh the page and try again.</p>`;
  }
}

$("customerDesignOrders").addEventListener("click", (event) => {
  if (event.target.closest("[data-customer-orders-refresh]")) loadCustomerCustomOrders();
});

function fillPillList(ul, items) {
  ul.innerHTML = "";
  (items || []).forEach((text) => {
    const li = document.createElement("li");
    li.textContent = text;
    ul.appendChild(li);
  });
}
function fillList(ul, items, makeItem) {
  ul.innerHTML = "";
  (items || []).forEach((item) => ul.appendChild(makeItem(item)));
}

function renderProductGrid(products) {
  const grid = $("productGrid");
  grid.innerHTML = "";
  products.forEach((p) => grid.appendChild(buildProductCard(p)));
}

function buildProductCard(p) {
  const card = document.createElement("div");
  card.className = "product-card";

  const img = document.createElement("img");
  img.className = "product-card-image";
  img.src = p.image_url || PLACEHOLDER_IMG;
  img.alt = p.product_name;
  img.onerror = () => onImgError(img);

  const body = document.createElement("div");
  body.className = "product-card-body";

  const name = document.createElement("h3");
  name.className = "product-card-name";
  name.textContent = p.product_name;

  const id = document.createElement("div");
  id.className = "product-card-id";
  id.textContent = `Product ID: ${p.product_id}`;

  const price = document.createElement("div");
  price.className = "product-card-price";
  price.textContent = money(p.price);

  const sizes = document.createElement("div");
  sizes.className = "product-card-sizes";
  sizes.textContent = (p.available_sizes && p.available_sizes.length) ? "Sizes: " + p.available_sizes.join(" • ") : "";

  const sareeDetails = buildSareeDetails(p);

  const badge = document.createElement("span");
  badge.className = "stock-badge " + p.stock_status;
  badge.textContent = p.stock_status === "in_stock" ? "✓ In Stock" : p.stock_status === "low_stock" ? "⚠ Low Stock" : "✗ Out of Stock";

  const reason = document.createElement("p");
  reason.className = "product-card-reason";
  reason.innerHTML = `<strong>Why we recommend it:</strong> ${escapeHtml(p.reason || "")}`;

  const score = document.createElement("div");
  score.className = "match-score";
  score.textContent = `${p.match_score}% match`;

  const actions = document.createElement("div");
  actions.className = "product-card-actions";
  const tryBtn = document.createElement("button");
  tryBtn.className = "btn btn-primary btn-sm";
  tryBtn.type = "button";
  tryBtn.textContent = "Try This Look";
  tryBtn.disabled = p.stock_status === "out_of_stock";
  tryBtn.addEventListener("click", () => openTryOn(p));
  actions.appendChild(tryBtn);

  body.append(name, id, price, sizes, sareeDetails, badge, reason, score, actions);
  card.append(img, body);
  return card;
}

function buildSareeDetails(p) {
  const rows = [];
  if (p.sub_category) rows.push(["Type", p.sub_category]);
  if (p.fabric) rows.push(["Fabric", p.fabric]);
  if (p.pattern) rows.push(["Pattern", p.pattern]);
  if (typeof p.blouse_piece === "boolean") rows.push(["Blouse Piece", p.blouse_piece ? "Yes" : "No"]);

  const wrap = document.createElement("div");
  wrap.className = "saree-details";
  if (!rows.length) return wrap; // no saree-specific fields -- leave card unchanged from before
  wrap.innerHTML = rows.map(([label, value]) => `<div><strong>${escapeHtml(label)}:</strong> ${escapeHtml(String(value))}</div>`).join("");
  if (p.description) {
    const desc = document.createElement("p");
    desc.className = "saree-description";
    desc.textContent = p.description;
    wrap.appendChild(desc);
  }
  return wrap;
}

function renderLook(look) {
  const row = $("lookRow");
  row.innerHTML = "";
  (look.items || []).forEach((p, idx) => {
    if (idx > 0) {
      const plus = document.createElement("span");
      plus.className = "look-plus";
      plus.textContent = "+";
      row.appendChild(plus);
    }
    const item = document.createElement("div");
    item.className = "look-item";
    const img = document.createElement("img");
    img.src = p.image_url || PLACEHOLDER_IMG;
    img.alt = p.product_name;
    img.onerror = () => onImgError(img);
    const label = document.createElement("span");
    label.textContent = p.product_name;
    item.append(img, label);
    row.appendChild(item);
  });
  $("lookTotal").textContent = look.items && look.items.length > 1 ? `Total: ${money(look.total_price)}` : "";
}

function escapeHtml(str) {
  const div = document.createElement("div");
  div.textContent = str;
  return div.innerHTML;
}

// Download PDF report
$("downloadReportBtn").addEventListener("click", async () => {
  if (!lastRecommendationId) return;
  const btn = $("downloadReportBtn");
  btn.disabled = true;
  btn.textContent = "Generating…";
  const { ok, data } = await api(`/api/recommendations/${lastRecommendationId}/report`, { method: "POST" });
  btn.disabled = false;
  btn.textContent = "Download Report (PDF)";
  if (ok && data && data.ok && data.pdf_url) {
    window.open(data.pdf_url, "_blank");
  } else {
    alert((data && data.detail) || "Could not generate the report right now.");
  }
});

// ======================================================================
// Virtual try-on modal
// ======================================================================
const tryonModal = $("tryonModal");
$("tryonCloseBtn").addEventListener("click", () => { tryonModal.hidden = true; });
tryonModal.addEventListener("click", (e) => { if (e.target === tryonModal) tryonModal.hidden = true; });

// ======================================================================
// Cart — the piece originally flagged as missing from this project.
// Deliberately minimal: add, list, change quantity, remove. No
// checkout/payment (a separate feature, not part of this upgrade).
// ======================================================================
$("viewCartBtn").addEventListener("click", openCartModal);
$("studioViewCartBtn").addEventListener("click", openCartModal);
$("headerCartBtn")?.addEventListener("click", openCartModal);
$("proceedCheckoutBtn")?.addEventListener("click", () => showView("checkout"));
$("checkoutCompleteDemoBtn")?.addEventListener("click", () => showView("order-success"));

function updateCartCountBadge(count) {
  const badges = [$("cartCount"), $("studioCartCount"), $("headerCartCount")];

  badges.forEach((badge) => {
    if (!badge) return;

    if (count > 0) {
      badge.textContent = String(count);
      badge.hidden = false;
    } else {
      badge.hidden = true;
    }
  });
}
async function refreshCartCount() {
  try {
    const { ok, data } = await api("/api/cart");
    if (ok && data && data.ok) updateCartCountBadge(data.count);
  } catch (err) { /* silent — the badge just won't update, not worth surfacing */ }
}

async function addToCart(product, size, msgEl) {
  msgEl.textContent = "Adding…";
  try {
    const { ok, data } = await api("/api/cart", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ product_id: product.product_id, size: size || null, quantity: 1 }),
    });
    if (ok && data && data.ok) {
      msgEl.textContent = `Added ${size ? "size " + size + " " : ""}to your cart.`;
      updateCartCountBadge(data.count);
    } else {
      msgEl.textContent = (data && data.detail) || (data && data.message) || "Couldn't add that to your cart.";
    }
  } catch (err) {
    msgEl.textContent = MSG.serverError;
  }
}

function cartItemRowHtml(item) {
  return `
    <div class="cart-item-row" data-item-id="${item.id}">
      <img class="cart-item-image" src="${item.image_url}" alt="${escapeHtml(item.product_name)}" onerror="onImgError(this)" />
      <div class="cart-item-details">
        <div class="cart-item-name">${escapeHtml(item.product_name)}</div>
        <div class="cart-item-meta">${item.size ? "Size " + escapeHtml(item.size) + " · " : ""}${money(item.price)} each</div>
        <div class="cart-item-qty">
          <button type="button" data-cart-action="dec" data-item-id="${item.id}" aria-label="Decrease quantity">−</button>
          <span>${item.quantity}</span>
          <button type="button" data-cart-action="inc" data-item-id="${item.id}" aria-label="Increase quantity">+</button>
          <button type="button" class="cart-item-remove" data-cart-action="remove" data-item-id="${item.id}">Remove</button>
        </div>
      </div>
    </div>
  `;
}

function renderCart(data) {
  const body = $("cartBody");
  if (!data.items.length) {
    body.innerHTML = `<p class="size-note">Your cart is empty.</p>`;
    return;
  }
  body.innerHTML = `
    ${data.items.map(cartItemRowHtml).join("")}
    <div class="cart-subtotal"><span>Total</span><span>${money(data.subtotal)}</span></div>
    <button type="button" class="btn btn-accent btn-block cart-checkout-btn" id="proceedCheckoutBtn">Proceed to Checkout</button>
  `;
  $("proceedCheckoutBtn")?.addEventListener("click", () => showView("checkout"));
  body.querySelectorAll("[data-cart-action]").forEach((btn) => {
    btn.addEventListener("click", () => onCartAction(btn.dataset.cartAction, parseInt(btn.dataset.itemId, 10), data.items));
  });
}

async function onCartAction(action, itemId, currentItems) {
  const current = currentItems.find((i) => i.id === itemId);
  try {
    let result;
    if (action === "remove") {
      result = await api(`/api/cart/${itemId}`, { method: "DELETE" });
    } else {
      const nextQty = action === "inc" ? current.quantity + 1 : current.quantity - 1;
      result = await api(`/api/cart/${itemId}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ quantity: nextQty }),
      });
    }
    if (result.ok && result.data && result.data.ok) {
      renderCart(result.data);
      updateCartCountBadge(result.data.count);
    }
  } catch (err) {
    $("cartBody").innerHTML = `<p class="size-note">${MSG.serverError}</p>`;
  }
}

async function openCartModal() {
  showView("cart");
  $("cartBody").innerHTML = `<p class="size-note">Loading your cart…</p>`;
  try {
    const { ok, data } = await api("/api/cart");
    if (ok && data && data.ok) {
      renderCart(data);
      updateCartCountBadge(data.count);
    } else {
      $("cartBody").innerHTML = `<p class="size-note">${(data && data.detail) || "Couldn't load your cart."}</p>`;
    }
  } catch (err) {
    $("cartBody").innerHTML = `<p class="size-note">${MSG.serverError}</p>`;
  }
}

async function openTryOn(product) {
  $("tryonTitle").textContent = `Try This Look: ${product.product_name}`;
  initSizeRecommendBlock(product);
  initRealisticTryonBlock(product);

  if (!capturedBlob) {
    // No photo captured yet this session — let the shopper upload one
    // directly here instead of forcing them back through the camera flow.
    $("tryonBody").innerHTML = `
      <p>Upload a photo of yourself to try this on.</p>
      <input type="file" id="tryonUploadInput" accept="image/jpeg,image/png,image/webp" />
    `;
    tryonModal.hidden = false;
    $("tryonUploadInput").addEventListener("change", async (e) => {
      const uploaded = e.target.files[0];
      if (!uploaded) return;
      tryonPhotoBlob = uploaded;
      await runTryOnRequest(product, uploaded);
    });
    return;
  }

  tryonPhotoBlob = capturedBlob;
  await runTryOnRequest(product, capturedBlob);
}

// ======================================================================
// Size / Fit recommendation — Step B, generalized in Step E so both
// the try-on modal AND the Try-On Studio share this one implementation
// instead of two copies of the same API call.
// ======================================================================
const TRYON_MODAL_SIZE_IDS = {
  heightInput: "sizeHeightInput", result: "sizeRecommendResult", btn: "sizeRecommendBtn",
  sizeSelect: "cartSizeSelect", addToCartBtn: "addToCartBtn", addToCartMsg: "addToCartMsg",
};
const STUDIO_SIZE_IDS = {
  heightInput: "studioSizeHeightInput", result: "studioSizeRecommendResult", btn: "studioSizeRecommendBtn",
  sizeSelect: "studioCartSizeSelect", addToCartBtn: "studioAddToCartBtn", addToCartMsg: "studioAddToCartMsg",
};
const FALLBACK_SIZES = ["S", "M", "L", "XL"];

function populateSizeSelect(selectEl, product, preferredSize) {
  const sizes = (product.available_sizes && product.available_sizes.length) ? product.available_sizes : FALLBACK_SIZES;
  selectEl.innerHTML = sizes.map((s) => `<option value="${escapeHtml(s)}">${escapeHtml(s)}</option>`).join("");
  if (preferredSize && sizes.includes(preferredSize)) selectEl.value = preferredSize;
}

const STANDARD_SIZES = new Set(["S", "M", "L", "XL", "XS", "XXL"]);

function isFreeSizeProduct(product) {
  const sizes = product.available_sizes || [];
  return sizes.length > 0 && sizes.every((s) => !STANDARD_SIZES.has(String(s).toUpperCase()));
}

function initSizeRecommendBlockGeneric(product, ids, getPhotoBlob) {
  $(ids.heightInput).value = "";
  $(ids.result).innerHTML = "";
  $(ids.addToCartMsg).textContent = "";
  populateSizeSelect($(ids.sizeSelect), product, null);

  const controlsRow = $(ids.heightInput).closest(".size-recommend-controls");
  const btn = $(ids.btn);

  if (isFreeSizeProduct(product)) {
    // Body-measurement fit doesn't apply to a one-size/draped item —
    // skip straight to Add to Cart instead of offering a size check
    // that would just recommend the same single size back.
    if (controlsRow) controlsRow.hidden = true;
    $(ids.result).innerHTML = `<p class="size-note">This item is ${escapeHtml(product.available_sizes[0])} — no size recommendation needed.</p>`;
  } else {
    if (controlsRow) controlsRow.hidden = false;
    btn.disabled = false;
    btn.textContent = "Get Size Recommendation";
    // Reassigned (not addEventListener) so repeated opens don't stack
    // up duplicate handlers referencing stale products.
    btn.onclick = () => runSizeRecommendRequestGeneric(product, ids, getPhotoBlob);
  }

  const cartBtn = $(ids.addToCartBtn);
  cartBtn.onclick = () => addToCart(product, $(ids.sizeSelect).value, $(ids.addToCartMsg));
}

async function runSizeRecommendRequestGeneric(product, ids, getPhotoBlob) {
  const resultEl = $(ids.result);
  const photoBlob = getPhotoBlob();
  if (!photoBlob) {
    resultEl.innerHTML = `<p class="size-note">Add a photo first, then try again.</p>`;
    return;
  }
  const btn = $(ids.btn);
  btn.disabled = true;
  resultEl.innerHTML = `<p class="size-note">Estimating your size…</p>`;

  try {
    const form = new FormData();
    form.append("file", photoBlob, "capture.jpg");
    form.append("product_id", product.product_id);
    const heightVal = $(ids.heightInput).value;
    if (heightVal) form.append("height_cm", heightVal);

    const { ok, data } = await api("/api/size-recommend", { method: "POST", body: form });

    if (ok && data && data.ok) {
      resultEl.innerHTML = `
        <div class="size-result-card">
          <div><strong>Recommended Size:</strong> ${escapeHtml(data.recommended_size)}</div>
          <div><strong>Expected Fit:</strong> ${escapeHtml(data.expected_fit)}</div>
          <div><strong>Measurement Confidence:</strong> ${escapeHtml(data.confidence)}</div>
        </div>
        ${data.message ? `<p class="size-note">${escapeHtml(data.message)}</p>` : ""}
      `;
      populateSizeSelect($(ids.sizeSelect), product, data.recommended_size);
    } else {
      resultEl.innerHTML = `<p class="size-note">${escapeHtml((data && data.message) || "Couldn't estimate a size right now.")}</p>`;
    }
  } catch (err) {
    resultEl.innerHTML = `<p class="size-note">${MSG.serverError}</p>`;
  } finally {
    btn.disabled = false;
  }
}

function initSizeRecommendBlock(product) {
  initSizeRecommendBlockGeneric(product, TRYON_MODAL_SIZE_IDS, () => tryonPhotoBlob);
}

async function runTryOnRequest(product, photoBlob) {
  $("tryonBody").innerHTML = '<div class="spinner" aria-hidden="true"></div><p>Generating your virtual try-on…</p>';
  tryonModal.hidden = false;

  try {
    const form = new FormData();
    form.append("file", photoBlob, "capture.jpg");
    form.append("product_id", product.product_id);
    const { ok, data } = await api("/api/tryon", { method: "POST", body: form });

    if (ok && data && data.ok && data.image_url) {
      $("tryonBody").innerHTML = "";
      const img = document.createElement("img");
      img.src = data.image_url;
      img.alt = "Virtual try-on result";
      $("tryonBody").appendChild(img);
      const note = document.createElement("p");
      note.style.marginTop = "10px";
      note.style.fontSize = "12px";
      note.textContent = "Quick preview — proportional fit, not a photorealistic render.";
      $("tryonBody").appendChild(note);
    } else {
      $("tryonBody").innerHTML = `<p>${escapeHtml((data && data.message) || "Virtual try-on isn't available right now. You can still view the product details.")}</p>`;
    }
  } catch (err) {
    $("tryonBody").innerHTML = `<p>${MSG.serverError}</p>`;
  }
}

// ======================================================================
// Realistic AI Try-On — Step D, generalized in Step E for reuse in the
// Try-On Studio too. Calls a pretrained VTON model on a free external
// GPU endpoint (ai/tryon_provider.py). Not auto-fired (it can be
// slower, or unavailable) — the shopper opts in with the button.
// ======================================================================
const TRYON_MODAL_REALISTIC_IDS = { result: "realisticTryonResult", btn: "realisticTryonBtn" };
const STUDIO_REALISTIC_IDS = { result: "studioRealisticTryonResult", btn: "studioRealisticTryonBtn" };

function initRealisticTryonBlockGeneric(product, ids, getPhotoBlob) {
  $(ids.result).innerHTML = "";
  const btn = $(ids.btn);
  btn.disabled = false;
  btn.textContent = "Generate Realistic Try-On";
  btn.onclick = () => runRealisticTryOnRequestGeneric(product, ids, getPhotoBlob);
}

async function runRealisticTryOnRequestGeneric(product, ids, getPhotoBlob) {
  const resultEl = $(ids.result);
  const photoBlob = getPhotoBlob();
  if (!photoBlob) {
    resultEl.innerHTML = `<p class="size-note">Add a photo first, then try again.</p>`;
    return;
  }
  const btn = $(ids.btn);
  btn.disabled = true;
  btn.textContent = "Generating…";
  resultEl.innerHTML = `<div class="spinner" aria-hidden="true"></div><p class="size-note">This can take up to a minute…</p>`;

  try {
    const form = new FormData();
    form.append("file", photoBlob, "capture.jpg");
    form.append("product_id", product.product_id);
    const { ok, data } = await api("/api/tryon/realistic", { method: "POST", body: form });

    if (ok && data && data.ok && data.image_url) {
      resultEl.innerHTML = "";
      const img = document.createElement("img");
      img.src = data.image_url;
      img.alt = "Realistic AI try-on result";
      resultEl.appendChild(img);
      btn.textContent = "Regenerate";
    } else {
      resultEl.innerHTML = `<p class="size-note">${escapeHtml((data && data.message) || "Realistic Try-On is temporarily unavailable right now.")}</p>`;
      btn.textContent = "Generate Realistic Try-On";
    }
  } catch (err) {
    resultEl.innerHTML = `<p class="size-note">${MSG.serverError}</p>`;
    btn.textContent = "Generate Realistic Try-On";
  } finally {
    btn.disabled = false;
  }
}

function initRealisticTryonBlock(product) {
  initRealisticTryonBlockGeneric(product, TRYON_MODAL_REALISTIC_IDS, () => tryonPhotoBlob);
}

// ======================================================================
// Virtual Try-On Studio — multi-category (dresses, shirts/tops, pants,
// earrings/accessories). Additive: does not touch the try-on modal
// code above, which keeps working exactly as before for the
// per-product "Try This Look" shortcut on a recommended product card.
// ======================================================================
const TRYON_TABS = [
  { key: "saree", label: "Sarees", categories: ["Saree"] },
  { key: "dress", label: "Dresses", categories: ["Dress"] },
  { key: "shirt", label: "Shirts & Tops", categories: ["Shirt", "Top"] },
  { key: "pants", label: "Pants", categories: ["Bottom"] },
  { key: "earrings", label: "Earrings", categories: ["Accessory"], subCategory: "Earrings" },
  { key: "accessories", label: "Accessories", categories: ["Accessory"] },
];
const STUDIO_ACCEPTED_TYPES = ["image/jpeg", "image/jpg", "image/png", "image/webp"];
const STUDIO_MAX_BYTES = 5 * 1024 * 1024; // mirrors settings.upload.max_bytes server-side

let studioPhotoBlob = null;
let studioStream = null;
let studioBusy = false; // guards against duplicate/overlapping try-on requests
let studioSelectedProductId = null;
let activeTryonTabKey = null;
const studioProductCache = {};

const studioEls = {
  image: $("fittingImage"),
  video: $("studioVideo"),
  captureCanvas: $("studioCaptureCanvas"),
  arCanvas: $("studioArCanvas"),
  empty: $("fittingEmpty"),
  loading: $("fittingLoading"),
  status: $("studioStatus"),
  photoControls: $("studioPhotoControls"),
  cameraControls: $("studioCameraControls"),
  resultControls: $("studioResultControls"),
  sizeBlock: $("studioSizeRecommendBlock"),
  realisticBlock: $("studioRealisticTryonBlock"),
  uploadBtn: $("studioUploadBtn"),
  fileInput: $("studioFileInput"),
  cameraBtn: $("studioCameraBtn"),
  captureBtn: $("studioCaptureBtn"),
  cameraCancelBtn: $("studioCameraCancelBtn"),
  newPhotoBtn: $("studioNewPhotoBtn"),
  tabs: $("tryonTabs"),
  grid: $("assetDrawerGrid"),
};

function studioShowStatus(text, kind = "error") {
  studioEls.status.textContent = text;
  studioEls.status.classList.toggle("info", kind === "info");
  studioEls.status.hidden = false;
}
function studioHideStatus() { studioEls.status.hidden = true; }

function studioResetCanvas() {
  studioEls.image.hidden = true;
  studioEls.image.src = "";
  studioEls.video.hidden = true;
  studioEls.loading.hidden = true;
  studioEls.empty.hidden = false;
}

function studioShowPhoto(url) {
  studioEls.empty.hidden = true;
  studioEls.video.hidden = true;
  studioEls.loading.hidden = true;
  studioEls.image.src = url;
  studioEls.image.hidden = false;
}

function initTryonStudio() {
  studioPhotoBlob = null;
  studioSelectedProductId = null;
  studioBusy = false;
  studioStopCamera();
  studioResetCanvas();
  studioHideStatus();
  studioEls.photoControls.hidden = false;
  studioEls.cameraControls.hidden = true;
  studioEls.resultControls.hidden = true;
  studioEls.sizeBlock.hidden = true;
  studioEls.realisticBlock.hidden = true;
  renderTryonTabs();
  selectTryonTab(TRYON_TABS[0].key);
}

// --- Photo source A: upload ---
studioEls.uploadBtn.addEventListener("click", () => studioEls.fileInput.click());
studioEls.fileInput.addEventListener("change", (e) => {
  const file = e.target.files[0];
  e.target.value = ""; // allow re-choosing the same file later
  if (!file) return;
  studioHideStatus();

  if (!STUDIO_ACCEPTED_TYPES.includes(file.type)) {
    studioShowStatus("Please choose a JPG, PNG, or WEBP photo.");
    return;
  }
  if (file.size > STUDIO_MAX_BYTES) {
    studioShowStatus(`That photo is too large (max ${(STUDIO_MAX_BYTES / (1024 * 1024)).toFixed(0)}MB). Please choose a smaller file.`);
    return;
  }

  studioStopCamera();
  studioSelectedProductId = null;
  studioPhotoBlob = file;
  studioShowPhoto(URL.createObjectURL(file));
  studioEls.resultControls.hidden = false;
  renderAssetGrid();
});

// --- Photo source B: live camera (feature-detected, with graceful fallback) ---
async function studioStartCamera() {
  studioHideStatus();
  if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
    studioShowStatus(MSG.noCameraDevice);
    return;
  }
  studioEls.cameraBtn.disabled = true;
  try {
    studioStream = await navigator.mediaDevices.getUserMedia({
      video: { facingMode: "user", width: { ideal: 1280 }, height: { ideal: 960 } },
      audio: false,
    });
  } catch (err) {
    // Covers both permission denial and "no camera device found" —
    // getUserMedia rejects for either, so we can't distinguish without
    // enumerateDevices, and a generic-but-accurate message is safer
    // than guessing which one happened.
    studioShowStatus(MSG.cameraDenied);
    studioEls.cameraBtn.disabled = false;
    return;
  }
  studioEls.video.srcObject = studioStream;
  studioEls.empty.hidden = true;
  studioEls.image.hidden = true;
  studioEls.video.hidden = false;
  studioEls.photoControls.hidden = true;
  studioEls.cameraControls.hidden = false;
  studioEls.resultControls.hidden = true;
  studioEls.sizeBlock.hidden = true;
  studioEls.realisticBlock.hidden = true;
  studioEls.cameraBtn.disabled = false;
}

function studioStopCamera() {
  window.SnapRetailPoseTracker?.stop();
  if (studioStream) {
    studioStream.getTracks().forEach((t) => t.stop());
    studioStream = null;
  }
  studioEls.video.hidden = true;
  studioEls.cameraControls.hidden = true;
  studioEls.photoControls.hidden = false;
}

studioEls.cameraBtn.addEventListener("click", studioStartCamera);
studioEls.cameraCancelBtn.addEventListener("click", () => {
  studioStopCamera();
  if (studioPhotoBlob) studioEls.resultControls.hidden = false;
  else studioResetCanvas();
});

studioEls.captureBtn.addEventListener("click", () => {
  if (!studioStream) return;
  const video = studioEls.video;
  const canvas = studioEls.captureCanvas;
  canvas.width = video.videoWidth;
  canvas.height = video.videoHeight;
  const ctx = canvas.getContext("2d");
  ctx.translate(canvas.width, 0);
  ctx.scale(-1, 1); // undo the mirrored preview so the saved photo isn't flipped
  ctx.drawImage(video, 0, 0, canvas.width, canvas.height);
  canvas.toBlob((blob) => {
    if (!blob) { studioShowStatus(MSG.serverError); return; }
    studioStopCamera();
    studioSelectedProductId = null;
    studioPhotoBlob = blob;
    studioShowPhoto(URL.createObjectURL(blob));
    studioEls.resultControls.hidden = false;
    renderAssetGrid();
  }, "image/jpeg", 0.92);
});

studioEls.newPhotoBtn.addEventListener("click", () => {
  studioPhotoBlob = null;
  studioSelectedProductId = null;
  studioResetCanvas();
  studioEls.resultControls.hidden = true;
  studioEls.sizeBlock.hidden = true;
  studioEls.realisticBlock.hidden = true;
  renderAssetGrid();
});

// Never leave the studio's camera running in the background: stop it
// on tab close and whenever the shopper navigates to any other view.
window.addEventListener("beforeunload", () => {
  if (studioStream) studioStream.getTracks().forEach((t) => t.stop());
});
document.addEventListener("click", (e) => {
  const navBtn = e.target.closest("[data-nav]");
  if (navBtn && navBtn.dataset.nav !== "tryon-studio") studioStopCamera();
});

// --- Clothing asset drawer: category tabs backed by /api/products ---
function renderTryonTabs() {
  studioEls.tabs.innerHTML = "";
  TRYON_TABS.forEach((tab) => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "tryon-tab";
    btn.textContent = tab.label;
    btn.dataset.tabKey = tab.key;
    btn.addEventListener("click", () => selectTryonTab(tab.key));
    studioEls.tabs.appendChild(btn);
  });
}

async function selectTryonTab(key) {
  activeTryonTabKey = key;
  Array.from(studioEls.tabs.children).forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.tabKey === key);
  });
  await loadAssetsForTab(key);
}

async function loadAssetsForTab(key) {
  const tab = TRYON_TABS.find((t) => t.key === key);
  if (!tab) return;

  if (!studioProductCache[key]) {
    studioEls.grid.innerHTML = '<p class="asset-drawer-empty">Loading products…</p>';
    try {
      const results = await Promise.all(
        tab.categories.map((cat) => api(`/api/products?category=${encodeURIComponent(cat)}`))
      );
      let products = [];
      results.forEach(({ ok, data }) => {
        if (ok && data && data.ok && Array.isArray(data.products)) products = products.concat(data.products);
      });
      if (tab.subCategory) {
        products = products.filter((p) => (p.sub_category || "") === tab.subCategory);
      }
      studioProductCache[key] = products;
    } catch (err) {
      studioEls.grid.innerHTML = `<p class="asset-drawer-empty">${MSG.serverError}</p>`;
      return;
    }
  }

  renderAssetGrid();
}

function renderAssetGrid() {
  const products = studioProductCache[activeTryonTabKey] || [];
  if (products.length === 0) {
    studioEls.grid.innerHTML = '<p class="asset-drawer-empty">No products in this category yet.</p>';
    return;
  }

  studioEls.grid.innerHTML = "";
  products.forEach((p) => {
    const card = document.createElement("button");
    card.type = "button";
    card.className = "product-card asset-card" + (p.product_id === studioSelectedProductId ? " selected" : "");
    const outOfStock = p.stock_status === "out_of_stock";
    card.disabled = outOfStock;
    card.innerHTML = `
      <img class="product-card-image" src="${p.image_url || PLACEHOLDER_IMG}" alt="${escapeHtml(p.product_name)}" onerror="onImgError(this)" />
      <div class="product-card-body">
        <p class="product-card-name">${escapeHtml(p.product_name)}</p>
        <p class="product-card-price">${money(p.price)}</p>
        ${outOfStock ? '<span class="stock-badge out_of_stock">Out of stock</span>' : ""}
      </div>
    `;
    card.addEventListener("click", () => onAssetProductClick(p));
    studioEls.grid.appendChild(card);
  });
}

async function onAssetProductClick(product) {
  if (studioBusy) return; // one try-on request at a time

  // Live camera streaming, no photo captured yet -> Step C's fast
  // client-side AR preview, NOT the backend-generated try-on below.
  // Existing behavior (the code beneath this block) is untouched for
  // every other case (uploaded photo, or already-captured photo).
  if (studioStream) {
    await startLiveGarmentPreview(product);
    return;
  }

  if (!studioPhotoBlob) {
    studioShowStatus("Please add a photo first — upload one or use your camera.", "info");
    return;
  }

  studioBusy = true;
  studioSelectedProductId = product.product_id;
  renderAssetGrid();
  studioHideStatus();
  studioEls.empty.hidden = true;
  studioEls.image.hidden = true;
  studioEls.loading.hidden = false;
  studioEls.resultControls.hidden = true;

  try {
    const form = new FormData();
    form.append("file", studioPhotoBlob, "photo.jpg");
    form.append("product_id", product.product_id);
    const { ok, data } = await api("/api/tryon", { method: "POST", body: form });

    if (ok && data && data.ok && data.image_url) {
      studioShowPhoto(data.image_url);
      studioShowStatus("Quick preview — proportional fit, not a photorealistic render.", "info");
    } else {
      studioEls.loading.hidden = true;
      studioEls.empty.hidden = false;
      studioShowStatus((data && data.message) || "Virtual try-on isn't available right now. You can still view the product details.");
    }
  } catch (err) {
    studioEls.loading.hidden = true;
    studioEls.empty.hidden = false;
    studioShowStatus(MSG.serverError);
  } finally {
    studioBusy = false;
    studioEls.resultControls.hidden = false;
    studioEls.sizeBlock.hidden = false;
    studioEls.realisticBlock.hidden = false;
    initSizeRecommendBlockGeneric(product, STUDIO_SIZE_IDS, () => studioPhotoBlob);
    initRealisticTryonBlockGeneric(product, STUDIO_REALISTIC_IDS, () => studioPhotoBlob);
  }
}

document.querySelectorAll('[data-nav="tryon-studio"]').forEach((btn) => {
  btn.addEventListener("click", initTryonStudio);
});

// ======================================================================
// Live AR garment preview — Step C. Only active while the studio
// camera is streaming live (before "Capture Photo"). Purely
// client-side: no backend request per frame, no change to the
// existing /api/tryon generated-preview flow above.
// ======================================================================
async function startLiveGarmentPreview(product) {
  studioSelectedProductId = product.product_id;
  renderAssetGrid();
  studioHideStatus();

  if (!window.SnapRetailPoseTracker || !window.SnapRetailGarmentAR) {
    // Tracker/AR modules failed to load for some reason — fail soft,
    // same convention as pose_tracker.js itself.
    studioShowStatus("Live preview isn't available right now.", "error");
    return;
  }

  studioShowStatus("Loading live preview…", "info");
  const imageUrl = product.image_url || PLACEHOLDER_IMG;
  const renderer = await window.SnapRetailGarmentAR.createRenderer(imageUrl);

  // The shopper may have stopped the camera or picked something else
  // while the image was loading — don't resurrect a stale preview.
  if (!studioStream || studioSelectedProductId !== product.product_id) return;

  await window.SnapRetailPoseTracker.start(studioEls.video, studioEls.arCanvas, renderer);
  studioShowStatus("Live preview — move around to see it follow you. Tap \u201cCapture Photo\u201d for a generated try-on.", "info");
}

// ======================================================================
// Admin login
// ======================================================================
$("adminLoginForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  hideStatus($("adminLoginStatus"));
  const username = $("adminUsername").value.trim();
  const password = $("adminPassword").value;
  if (!username || !password) {
    showStatus($("adminLoginStatus"), "Enter both username and password.");
    return;
  }

  const btn = $("adminLoginBtn");
  btn.disabled = true; btn.textContent = "Logging in…";

  const { ok, data } = await api("/api/admin/login", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ username, password }),
  });

  btn.disabled = false; btn.textContent = "Log In";

  if (!ok || !data || !data.ok) {
    showStatus($("adminLoginStatus"), (data && data.detail) || "Invalid username or password.");
    return;
  }

  $("adminPassword").value = "";
  showView("admin-dashboard");
  loadAdminDashboard();
});

$("adminLogoutBtn").addEventListener("click", async () => {
  await api("/api/admin/logout", { method: "POST" });
  showView("landing");
});

$("designerLoginForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  hideStatus($("designerLoginStatus"));
  const username = $("designerUsername").value.trim();
  const password = $("designerPassword").value;
  if (!username || !password) {
    showStatus($("designerLoginStatus"), "Enter both username and password.");
    return;
  }
  const button = $("designerLoginBtn");
  button.disabled = true;
  button.textContent = "Logging in…";
  try {
    const { ok, data } = await api("/api/designer/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ username, password }),
    });
    if (!ok || !data || !data.ok) {
      showStatus($("designerLoginStatus"), (data && data.detail) || "Invalid username or password.");
      return;
    }
    $("designerPassword").value = "";
    showView("designer-dashboard");
    await loadDesignerOrders();
  } catch (error) {
    showStatus($("designerLoginStatus"), MSG.serverError);
  } finally {
    button.disabled = false;
    button.textContent = "Log In";
  }
});

$("designerLogoutBtn").addEventListener("click", async () => {
  await api("/api/designer/logout", { method: "POST" });
  showView("landing");
});
$("designerRefreshBtn").addEventListener("click", loadDesignerOrders);

// ======================================================================
// Admin dashboard
// ======================================================================
const adminTabButtons = Array.from(document.querySelectorAll("[data-admin-tab]"));
const adminPanels = Array.from(document.querySelectorAll("[data-admin-panel]"));

adminTabButtons.forEach((btn) => {
  btn.addEventListener("click", () => {
    const tab = btn.dataset.adminTab;
    adminTabButtons.forEach((b) => b.classList.toggle("active", b.dataset.adminTab === tab));
    adminPanels.forEach((p) => { p.hidden = p.dataset.adminPanel !== tab; });
    if (tab === "products") loadAdminProducts();
    if (tab === "inventory") loadInventory();
    if (tab === "custom-orders") loadAdminCustomOrders();
    if (tab === "add-product" && !$("pf-editing-id").value) resetProductForm();
  });
});

async function loadAdminCustomOrders() {
  const [ordersResult, designersResult] = await Promise.all([
    api("/api/admin/custom-orders"),
    api("/api/admin/designers"),
  ]);
  if (!ordersResult.ok || !ordersResult.data || !ordersResult.data.ok) {
    $("adminCustomOrders").innerHTML = `<div class="admin-panel-card"><p class="admin-hint">${escapeHtml((ordersResult.data && ordersResult.data.detail) || "Could not load custom orders.")}</p></div>`;
    return;
  }
  const designersReady = designersResult.ok && designersResult.data && designersResult.data.ok;
  const designers = designersReady ? designersResult.data.designers : [];
  renderDesignerTeam(
    designers,
    designersReady ? "" : (designersResult.data && designersResult.data.detail) || "Could not load designer accounts.",
  );
  renderAdminCustomOrders(ordersResult.data.orders, designers);
}

function renderDesignerTeam(designers, errorMessage = "") {
  const container = $("designerTeamList");
  container.innerHTML = errorMessage
    ? `<p class="admin-hint">${escapeHtml(errorMessage)}</p>`
    : designers.length
    ? `<p class="admin-hint">Active designer accounts: ${designers.map((designer) => escapeHtml(designer.username)).join(", ")}</p>`
    : `<p class="admin-hint">Add a designer account to start assigning projects.</p>`;
}

function customerAiMediaHtml(order) {
  const item = (url, alt, label) => url
    ? `<a class="custom-design-preview" href="${escapeHtml(url)}" target="_blank" rel="noopener"><img src="${escapeHtml(url)}" alt="${alt}" /><span>${label}</span></a>`
    : "";
  const html = item(order.generated_image, "AI-generated garment", "AI-generated garment") +
    item(order.tryon_image, "Customer try-on preview", "Customer try-on preview");
  return html ? `<div class="custom-order-media">${html}</div>` : "";
}

function renderAdminCustomOrders(orders, designers) {
  const container = $("adminCustomOrders");
  if (!orders.length) {
    container.innerHTML = `<div class="admin-panel-card"><p class="admin-hint">No custom design requests yet.</p></div>`;
    return;
  }
  container.innerHTML = orders.map((order) => {
    const media = (order.reference_images || []).map((url) =>
      `<a href="${escapeHtml(url)}" target="_blank" rel="noopener"><img src="${escapeHtml(url)}" alt="Customer reference image" /></a>`
    ).join("");
    const assignmentLocked = order.status === "submitted" || order.status === "approved";
    return `
      <article class="admin-panel-card custom-order-card" data-order-id="${order.id}">
        <div class="custom-order-card-head">
          <div><span class="eyebrow">Request #${order.id} · ${escapeHtml(order.customer_name || "Customer")}</span>
            <h2 class="admin-h2">${escapeHtml(order.outfit_type)}</h2></div>
          <span class="status-pill order-${escapeHtml(order.status)}">${escapeHtml(customOrderStatusLabel(order.status))}</span>
        </div>
        <div class="custom-order-specs">
          <span><strong>Color</strong>${escapeHtml(order.color)}</span>
          <span><strong>Fabric</strong>${escapeHtml(order.fabric)}</span>
          <span><strong>Style</strong>${escapeHtml(order.style)}</span>
          <span><strong>Stones</strong>${escapeHtml(order.stones)}</span>
          <span><strong>Embroidery</strong>${escapeHtml(order.embroidery)}</span>
          <span><strong>Designer</strong>${escapeHtml(order.designer_username || "Not assigned")}</span>
        </div>
        ${order.notes ? `<p class="custom-order-notes">${escapeHtml(order.notes)}</p>` : ""}
        ${media ? `<div class="custom-order-media">${media}</div>` : `<p class="admin-hint">No reference images provided.</p>`}
        ${customerAiMediaHtml(order)}
        ${order.design_image ? `<a class="custom-design-preview" href="${escapeHtml(order.design_image)}" target="_blank" rel="noopener"><img src="${escapeHtml(order.design_image)}" alt="Designer submission" /><span>View submitted design</span></a>` : ""}
        ${order.designer_note ? `<p class="custom-order-notes"><strong>Designer note:</strong> ${escapeHtml(order.designer_note)}</p>` : ""}
        ${order.admin_feedback ? `<p class="custom-order-feedback"><strong>Previous review:</strong> ${escapeHtml(order.admin_feedback)}</p>` : ""}
        <form class="custom-order-assign" data-order-id="${order.id}">
          <label class="field"><span class="field-label">Assign to designer</span>
            <select name="designer_id" ${assignmentLocked || !designers.length ? "disabled" : ""} required>
              <option value="">Choose a designer</option>
              ${designers.map((designer) => `<option value="${designer.id}" ${designer.id === order.designer_id ? "selected" : ""}>${escapeHtml(designer.username)}</option>`).join("")}
            </select>
          </label>
          <button class="btn btn-ghost btn-sm" type="submit" ${assignmentLocked || !designers.length ? "disabled" : ""}>${order.designer_id ? "Reassign" : "Assign Project"}</button>
        </form>
        ${order.status === "submitted" ? `
          <div class="custom-order-review">
            <label class="field"><span class="field-label">Review feedback</span>
              <textarea name="review_feedback" rows="2" maxlength="2000" placeholder="Add notes for the designer (required when requesting revisions)"></textarea>
            </label>
            <div class="custom-order-actions">
              <button class="btn btn-ghost" type="button" data-review-action="revision_requested">Request Revision</button>
              <button class="btn btn-accent" type="button" data-review-action="approved">Approve Design</button>
            </div>
          </div>` : ""}
      </article>`;
  }).join("");
}

$("designerCreateForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  const button = $("designerCreateBtn");
  button.disabled = true;
  hideStatus($("designerCreateStatus"));
  try {
    const { ok, data } = await api("/api/admin/designers", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(Object.fromEntries(new FormData(form))),
    });
    if (!ok || !data || !data.ok) {
      showStatus($("designerCreateStatus"), (data && data.detail) || "Could not create designer account.");
      return;
    }
    showStatus($("designerCreateStatus"), `Designer account "${data.designer.username}" created.`, true);
    form.reset();
    await loadAdminCustomOrders();
  } catch (error) {
    showStatus($("designerCreateStatus"), MSG.serverError);
  } finally {
    button.disabled = false;
  }
});

$("adminCustomOrders").addEventListener("submit", async (event) => {
  const form = event.target.closest(".custom-order-assign");
  if (!form) return;
  event.preventDefault();
  const orderId = form.dataset.orderId;
  const designerId = new FormData(form).get("designer_id");
  if (!designerId) return;
  const button = form.querySelector("button");
  button.disabled = true;
  try {
    const { ok, data } = await api(`/api/admin/custom-orders/${orderId}/assign`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ designer_id: Number(designerId) }),
    });
    if (!ok || !data || !data.ok) {
      alert((data && data.detail) || "Could not assign this project.");
      return;
    }
    await loadAdminCustomOrders();
  } catch (error) {
    alert(MSG.serverError);
  } finally {
    button.disabled = false;
  }
});

$("adminCustomOrders").addEventListener("click", async (event) => {
  const button = event.target.closest("[data-review-action]");
  if (!button) return;
  const card = button.closest(".custom-order-card");
  const feedback = card.querySelector('[name="review_feedback"]').value.trim();
  if (button.dataset.reviewAction === "revision_requested" && !feedback) {
    alert("Please add feedback before requesting a revision.");
    return;
  }
  button.disabled = true;
  try {
    const { ok, data } = await api(`/api/admin/custom-orders/${card.dataset.orderId}/review`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ status: button.dataset.reviewAction, feedback }),
    });
    if (!ok || !data || !data.ok) {
      alert((data && data.detail) || "Could not save the design review.");
      return;
    }
    await loadAdminCustomOrders();
  } catch (error) {
    alert(MSG.serverError);
  } finally {
    button.disabled = false;
  }
});

async function loadDesignerOrders() {
  const container = $("designerProjectList");
  container.innerHTML = `<div class="admin-panel-card"><p class="admin-hint">Loading your projects…</p></div>`;
  try {
    const { ok, data } = await api("/api/designer/orders");
    if (!ok || !data || !data.ok) {
      container.innerHTML = `<div class="admin-panel-card"><p class="admin-hint">${escapeHtml((data && data.detail) || "Could not load assigned projects.")}</p></div>`;
      return;
    }
    renderDesignerOrders(data.orders);
  } catch (error) {
    container.innerHTML = `<div class="admin-panel-card"><p class="admin-hint">Could not load projects. Refresh and try again.</p></div>`;
  }
}

function renderDesignerOrders(orders) {
  const container = $("designerProjectList");
  if (!orders.length) {
    container.innerHTML = `<div class="admin-panel-card"><p class="admin-hint">No projects have been assigned to you yet.</p></div>`;
    return;
  }
  container.innerHTML = orders.map((order) => {
    const media = (order.reference_images || []).map((url) =>
      `<a href="${escapeHtml(url)}" target="_blank" rel="noopener"><img src="${escapeHtml(url)}" alt="Customer reference image" /></a>`
    ).join("");
    const canEdit = ["assigned", "in_progress", "revision_requested"].includes(order.status);
    return `
      <article class="admin-panel-card custom-order-card designer-order-card" data-order-id="${order.id}">
        <div class="custom-order-card-head">
          <div><span class="eyebrow">Request #${order.id} · ${escapeHtml(order.customer_name || "Customer")}</span>
            <h2 class="admin-h2">${escapeHtml(order.outfit_type)}</h2></div>
          <span class="status-pill order-${escapeHtml(order.status)}">${escapeHtml(customOrderStatusLabel(order.status))}</span>
        </div>
        <div class="custom-order-specs">
          <span><strong>Color</strong>${escapeHtml(order.color)}</span>
          <span><strong>Fabric</strong>${escapeHtml(order.fabric)}</span>
          <span><strong>Style</strong>${escapeHtml(order.style)}</span>
          <span><strong>Stones</strong>${escapeHtml(order.stones)}</span>
          <span><strong>Embroidery</strong>${escapeHtml(order.embroidery)}</span>
        </div>
        ${order.notes ? `<p class="custom-order-notes"><strong>Customer notes:</strong> ${escapeHtml(order.notes)}</p>` : ""}
        ${media ? `<div class="custom-order-media">${media}</div>` : `<p class="admin-hint">No reference images provided.</p>`}
        ${customerAiMediaHtml(order)}
        ${order.admin_feedback ? `<p class="custom-order-feedback"><strong>Admin feedback:</strong> ${escapeHtml(order.admin_feedback)}</p>` : ""}
        ${order.design_image ? `<a class="custom-design-preview" href="${escapeHtml(order.design_image)}" target="_blank" rel="noopener"><img src="${escapeHtml(order.design_image)}" alt="Current design submission" /><span>Current submission</span></a>` : ""}
        ${canEdit ? `
          <div class="designer-order-actions">
            ${order.status !== "in_progress" ? `<button class="btn btn-ghost" type="button" data-designer-status="in_progress">Mark In Progress</button>` : ""}
            <form class="designer-upload-form" data-order-id="${order.id}">
              <label class="field"><span class="field-label">Upload completed design</span>
                <input type="file" name="image" accept="image/jpeg,image/png,image/webp" required />
              </label>
              <label class="field"><span class="field-label">Note for admin</span>
                <textarea name="note" rows="2" maxlength="2000"></textarea>
              </label>
              <button class="btn btn-accent" type="submit">Submit Design</button>
            </form>
          </div>` : ""}
      </article>`;
  }).join("");
}

$("designerProjectList").addEventListener("click", async (event) => {
  const button = event.target.closest("[data-designer-status]");
  if (!button) return;
  const card = button.closest(".custom-order-card");
  button.disabled = true;
  try {
    const { ok, data } = await api(`/api/designer/orders/${card.dataset.orderId}/status`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ status: button.dataset.designerStatus }),
    });
    if (!ok || !data || !data.ok) {
      alert((data && data.detail) || "Could not update project status.");
      return;
    }
    await loadDesignerOrders();
  } catch (error) {
    alert(MSG.serverError);
  } finally {
    button.disabled = false;
  }
});

$("designerProjectList").addEventListener("submit", async (event) => {
  const form = event.target.closest(".designer-upload-form");
  if (!form) return;
  event.preventDefault();
  const button = form.querySelector('button[type="submit"]');
  button.disabled = true;
  try {
    const { ok, data } = await api(`/api/designer/orders/${form.dataset.orderId}/design`, {
      method: "POST",
      body: new FormData(form),
    });
    if (!ok || !data || !data.ok) {
      alert((data && data.detail) || "Could not upload your design.");
      return;
    }
    await loadDesignerOrders();
  } catch (error) {
    alert(MSG.serverError);
  } finally {
    button.disabled = false;
  }
});

async function loadAdminDashboard() {
  await loadAdminStats();
  await loadAdminProducts();
}

async function loadAdminStats() {
  const { ok, data } = await api("/api/admin/stats");
  if (!ok || !data || !data.ok) return;
  const s = data.stats;
  $("statTotal").textContent = s.total_products;
  $("statActive").textContent = s.active_products;
  $("statLow").textContent = s.low_stock;
  $("statOut").textContent = s.out_of_stock;
  renderAdminDashboardExtras();
}

function renderAdminDashboardExtras() {
  const recentEl = $("adminRecentList");
  if (recentEl && allAdminProducts.length) {
    const recent = allAdminProducts.slice(0, 6);
    recentEl.innerHTML = recent.map((p) => {
      const statusLabel = !p.is_active ? "inactive" : p.stock_status;
      const statusText = !p.is_active ? "Inactive" : p.stock_status === "in_stock" ? "In Stock" : p.stock_status === "low_stock" ? "Low Stock" : "Out of Stock";
      return `<div class="admin-recent-row">
        <img class="table-thumb" src="${p.image_url}" alt="" onerror="onImgError(this)" />
        <div class="admin-recent-meta">
          <strong>${escapeHtml(p.product_name)}</strong>
          <span>${escapeHtml(p.product_id)} · ${money(p.price)}</span>
        </div>
        <span class="status-pill ${statusLabel}">${statusText}</span>
      </div>`;
    }).join("");
  }
  const chartEl = $("adminInventoryChart");
  if (chartEl) {
    const total = parseInt($("statTotal")?.textContent, 10) || 0;
    const low = parseInt($("statLow")?.textContent, 10) || 0;
    const out = parseInt($("statOut")?.textContent, 10) || 0;
    const inn = Math.max(0, total - low - out);
    const sum = Math.max(inn + low + out, 1);
    const inPct = (inn / sum) * 100;
    const lowPct = (low / sum) * 100;
    chartEl.style.background = `conic-gradient(var(--ok) 0 ${inPct}%, var(--warn) ${inPct}% ${inPct + lowPct}%, var(--error) ${inPct + lowPct}% 100%)`;
  }
}

let allAdminProducts = [];

async function loadAdminProducts() {
  const { ok, data } = await api("/api/admin/products?status=all");
  if (!ok || !data || !data.ok) return;
  allAdminProducts = data.products;
  renderProductTable();
  renderAdminDashboardExtras();
}

function renderProductTable() {
  const search = $("productSearch").value.trim().toLowerCase();
  const statusFilter = $("productStatusFilter").value;

  let rows = allAdminProducts;
  if (search) {
    rows = rows.filter((p) => p.product_name.toLowerCase().includes(search) || p.product_id.toLowerCase().includes(search));
  }
  if (statusFilter === "active") rows = rows.filter((p) => p.is_active);
  if (statusFilter === "inactive") rows = rows.filter((p) => !p.is_active);

  const tbody = $("productTableBody");
  tbody.innerHTML = "";

  if (!rows.length) {
    const tr = document.createElement("tr");
    tr.innerHTML = `<td colspan="11" style="text-align:center;color:var(--ink-faint);padding:24px;">No products found.</td>`;
    tbody.appendChild(tr);
    return;
  }

  rows.forEach((p) => {
    const tr = document.createElement("tr");

    const statusLabel = !p.is_active ? "inactive" : p.stock_status;
    const statusText = !p.is_active ? "Inactive" : p.stock_status === "in_stock" ? "In Stock" : p.stock_status === "low_stock" ? "Low Stock" : "Out of Stock";

    tr.innerHTML = `
      <td><img class="table-thumb" src="${p.image_url}" alt="" onerror="onImgError(this)"></td>
      <td>${escapeHtml(p.product_id)}</td>
      <td>${escapeHtml(p.product_name)}</td>
      <td>${escapeHtml(p.category)}</td>
      <td>${escapeHtml(p.gender)}</td>
      <td>${escapeHtml(p.primary_color)}</td>
      <td>${money(p.price)}</td>
      <td>${(p.available_sizes || []).join(", ")}</td>
      <td>${p.stock_quantity}</td>
      <td><span class="status-pill ${statusLabel}">${statusText}</span></td>
      <td class="row-actions"></td>
    `;

    const actionsCell = tr.querySelector(".row-actions");
    const editBtn = document.createElement("button");
    editBtn.className = "btn btn-ghost btn-sm";
    editBtn.textContent = "Edit";
    editBtn.addEventListener("click", () => editProduct(p));

    const toggleBtn = document.createElement("button");
    toggleBtn.className = "btn btn-danger btn-sm";
    toggleBtn.textContent = p.is_active ? "Delete" : "Reactivate";
    toggleBtn.addEventListener("click", () => toggleProductActive(p));

    actionsCell.append(editBtn, toggleBtn);
    tbody.appendChild(tr);
  });
}

$("productSearch").addEventListener("input", renderProductTable);
$("productStatusFilter").addEventListener("change", renderProductTable);

async function toggleProductActive(p) {
  if (p.is_active) {
    if (!confirm(`Deactivate "${p.product_name}"? It will no longer be shown to customers.`)) return;
    await api(`/api/admin/products/${encodeURIComponent(p.product_id)}`, { method: "DELETE" });
  } else {
    await api(`/api/admin/products/${encodeURIComponent(p.product_id)}/activate`, { method: "POST" });
  }
  await loadAdminStats();
  await loadAdminProducts();
}

async function loadInventory() {
  const { ok, data } = await api("/api/admin/products?status=active");
  if (!ok || !data || !data.ok) return;
  const tbody = $("inventoryTableBody");
  tbody.innerHTML = "";
  data.products.forEach((p) => {
    const tr = document.createElement("tr");
    const statusText = p.stock_status === "in_stock" ? "In Stock" : p.stock_status === "low_stock" ? "Low Stock" : "Out of Stock";
    tr.innerHTML = `
      <td>${escapeHtml(p.product_id)}</td>
      <td>${escapeHtml(p.product_name)}</td>
      <td>${p.stock_quantity}</td>
      <td><span class="status-pill ${p.stock_status}">${statusText}</span></td>
    `;
    tbody.appendChild(tr);
  });
}

// ------------------------------------------------------------------
// Add / Edit product form
// ------------------------------------------------------------------
const pfFields = [
  "pf-product-id", "pf-product-name", "pf-category", "pf-sub-category", "pf-gender",
  "pf-primary-color", "pf-secondary-color", "pf-style", "pf-occasion", "pf-season",
  "pf-age-group", "pf-price", "pf-stock", "pf-sizes", "pf-description",
  "pf-fabric", "pf-pattern", "pf-blouse-piece",
];

function resetProductForm() {
  $("pf-editing-id").value = "";
  pfFields.forEach((id) => { $(id).value = ""; });
  $("pf-image").value = "";
  $("pf-image-preview").hidden = true;
  $("pf-product-id").disabled = false;
  $("productFormTitle").textContent = "Add Product";
  $("productFormSubmitBtn").textContent = "Add Product";
  $("productFormCancelBtn").hidden = true;
  hideStatus($("productFormStatus"));
}

function editProduct(p) {
  $("pf-editing-id").value = p.product_id;
  $("pf-product-id").value = p.product_id;
  $("pf-product-id").disabled = true;
  $("pf-product-name").value = p.product_name;
  $("pf-category").value = p.category;
  $("pf-sub-category").value = p.sub_category || "";
  $("pf-gender").value = p.gender;
  $("pf-primary-color").value = p.primary_color;
  $("pf-secondary-color").value = p.secondary_color || "";
  $("pf-style").value = p.style || "";
  $("pf-occasion").value = p.occasion || "";
  $("pf-season").value = p.season || "";
  $("pf-age-group").value = p.age_group || "";
  $("pf-price").value = p.price;
  $("pf-stock").value = p.stock_quantity;
  $("pf-sizes").value = (p.available_sizes || []).join(", ");
  $("pf-description").value = p.description || "";
  $("pf-fabric").value = p.fabric || "";
  $("pf-pattern").value = p.pattern || "";
  $("pf-blouse-piece").value = p.blouse_piece === true ? "true" : p.blouse_piece === false ? "false" : "";

  const preview = $("pf-image-preview");
  preview.src = p.image_url;
  preview.hidden = false;
  preview.onerror = () => onImgError(preview);

  $("productFormTitle").textContent = `Edit Product — ${p.product_id}`;
  $("productFormSubmitBtn").textContent = "Save Changes";
  $("productFormCancelBtn").hidden = false;
  hideStatus($("productFormStatus"));

  adminTabButtons.forEach((b) => b.classList.toggle("active", b.dataset.adminTab === "add-product"));
  adminPanels.forEach((p2) => { p2.hidden = p2.dataset.adminPanel !== "add-product"; });
}

$("productFormCancelBtn").addEventListener("click", resetProductForm);

$("productForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  hideStatus($("productFormStatus"));

  const editingId = $("pf-editing-id").value;
  const productId = $("pf-product-id").value.trim();
  const name = $("pf-product-name").value.trim();
  const category = $("pf-category").value.trim();
  const gender = $("pf-gender").value;
  const primaryColor = $("pf-primary-color").value.trim();
  const price = $("pf-price").value;
  const stock = $("pf-stock").value;

  if (!productId || !name || !category || !gender || !primaryColor || price === "" || stock === "") {
    showStatus($("productFormStatus"), "Please fill in all required fields.");
    return;
  }

  const form = new FormData();
  if (!editingId) form.append("product_id", productId);
  form.append("product_name", name);
  form.append("category", category);
  form.append("gender", gender);
  form.append("primary_color", primaryColor);
  form.append("price", price);
  form.append("stock_quantity", stock);
  form.append("sub_category", $("pf-sub-category").value.trim());
  form.append("secondary_color", $("pf-secondary-color").value.trim());
  form.append("style", $("pf-style").value.trim());
  form.append("occasion", $("pf-occasion").value.trim());
  form.append("season", $("pf-season").value.trim());
  form.append("age_group", $("pf-age-group").value.trim());
  form.append("available_sizes", $("pf-sizes").value.trim());
  form.append("description", $("pf-description").value.trim());
  form.append("fabric", $("pf-fabric").value.trim());
  form.append("pattern", $("pf-pattern").value.trim());
  const blousePieceVal = $("pf-blouse-piece").value;
  if (blousePieceVal) form.append("blouse_piece", blousePieceVal);

  const imageFile = $("pf-image").files[0];
  if (imageFile) form.append("image", imageFile);

  const btn = $("productFormSubmitBtn");
  btn.disabled = true;
  const originalLabel = btn.textContent;
  btn.textContent = "Saving…";

  let result;
  if (editingId) {
    result = await api(`/api/admin/products/${encodeURIComponent(editingId)}`, { method: "PUT", body: form });
  } else {
    result = await api("/api/admin/products", { method: "POST", body: form });
  }

  btn.disabled = false;
  btn.textContent = originalLabel;

  if (!result.ok || !result.data || !result.data.ok) {
    showStatus($("productFormStatus"), (result.data && result.data.detail) || "Could not save the product. Please check the fields and try again.");
    return;
  }

  const eligibility = result.data.recommendation_eligibility;
  let statusMsg = editingId ? "Product updated." : "Product added.";
  if (eligibility) {
    const issues = [...(eligibility.exclusion_reasons || []), ...(eligibility.warnings || [])];
    if (issues.length) {
      statusMsg += " " + issues.join(" ");
    }
  }
  showStatus($("productFormStatus"), statusMsg, (eligibility ? eligibility.filter_eligible : true));
  resetProductForm();
  await loadAdminStats();
  await loadAdminProducts();
});

// ======================================================================
// Boot
// ======================================================================
showView("landing");
