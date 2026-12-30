import * as THREE from "./vendor/three.module.min.js";
import { GLTFLoader } from "./vendor/GLTFLoader.js";
import { RoomEnvironment } from "./vendor/RoomEnvironment.js";

const PAGE_SIZE = 4;
const CHEST_TEX_SIZE = 1024;
const CHEST_BASE_SIZE = 512;

// Design Bible Section 2B: All 10 Canon Animation States + legacy aliases
const STATE_META = {
  idle: { label: "Standby", clip: "Idle", ringColor: 0x9aa6b4, ringOpacity: 0.18, timeScale: 1.0 },
  wake: { label: "Ready", clip: "Wake", ringColor: 0x0f766e, ringOpacity: 0.36, timeScale: 1.0, once: true },
  listening: { label: "Listening", clip: "Listening", ringColor: 0x0f766e, ringOpacity: 0.42, timeScale: 1.0 },
  scanning: { label: "Scanning", clip: "Scanning", ringColor: 0xb45309, ringOpacity: 0.48, timeScale: 1.0 },
  pain_scale: { label: "Pain Scale", clip: "PainScale", ringColor: 0x0f766e, ringOpacity: 0.40, timeScale: 1.0 },
  speaking: { label: "Speaking", clip: "Speaking", ringColor: 0x0f766e, ringOpacity: 0.42, timeScale: 1.0 },
  empathy: { label: "Care", clip: "Empathy", ringColor: 0x0f766e, ringOpacity: 0.36, timeScale: 0.92 },
  confused: { label: "Clarify", clip: "Confused", ringColor: 0x4a5568, ringOpacity: 0.32, timeScale: 1.0 },
  low_battery: { label: "Low Battery", clip: "LowBattery", ringColor: 0xd9383a, ringOpacity: 0.46, timeScale: 0.5 },
  deactivating: { label: "Deactivating", clip: "Deactivating", ringColor: 0x9aa6b4, ringOpacity: 0.20, timeScale: 1.0, once: true },
  // Legacy state aliases kept for backward compatibility
  looking: { label: "Looking", clip: "Looking", ringColor: 0xb45309, ringOpacity: 0.48, timeScale: 1.0 },
  thinking: { label: "Thinking", clip: "Thinking", ringColor: 0x4a5568, ringOpacity: 0.28, timeScale: 1.0 },
  error: { label: "Check device", clip: "Error", ringColor: 0xd9383a, ringOpacity: 0.48, timeScale: 0.5 },
};

const GESTURE_CLIPS = {
  wave: "Gesture_Wave",
  explain: "Gesture_Explain",
  comfort: "Gesture_Comfort",
  nod: "Gesture_Nod",
  curious: "Gesture_Curious",
  calm: "Speaking",
};

const ONE_SHOT_GESTURES = new Set(["wave", "nod"]);

const appShell = document.getElementById("app-shell");
const canvas = document.getElementById("baymax-canvas");
const sceneLoading = document.getElementById("scene-loading");
const sceneFallback = document.getElementById("scene-fallback");
const sceneFallbackReason = document.getElementById("scene-fallback-reason");
const statusBar = document.getElementById("status-bar");
const stateLabel = document.getElementById("state-label");
const subtitleText = document.getElementById("subtitle-text");
const chatForm = document.getElementById("chat-form");
const chatInput = document.getElementById("chat-input");
const chatSubmit = document.getElementById("chat-submit");

const btnMotion = document.getElementById("btn-motion");
const btnMinimize = document.getElementById("btn-minimize");
const btnQuit = document.getElementById("btn-quit");

const healthDrawer = document.getElementById("health-drawer");
const drawerTitle = document.getElementById("drawer-title");
const btnCloseDrawer = document.getElementById("btn-close-drawer");
const drawerLoading = document.getElementById("drawer-loading");
const drawerEmpty = document.getElementById("drawer-empty");
const drawerError = document.getElementById("drawer-error");
const drawerErrorText = document.getElementById("drawer-error-text");
const logList = document.getElementById("log-list");
const drawerFooter = document.getElementById("drawer-footer");
const btnPrevPage = document.getElementById("btn-prev-page");
const btnNextPage = document.getElementById("btn-next-page");
const pagerStatus = document.getElementById("pager-status");

const reducedMotionQuery = window.matchMedia("(prefers-reduced-motion: reduce)");

const uiState = {
  state: "idle",
  subtitle: "",
  visible: true,
  health_panel_open: false,
  health_logs_loading: false,
  health_logs: [],
  health_logs_error: null,
  chest_screen: null,
  highlight: null,
  speech_rms: 0.0,
  gesture: null,
  can_chat: false,
  chat_busy: false,
  page: 0,
  windowPaused: false,
  userMotionPaused: reducedMotionQuery.matches,
};

let chatSubmitInFlight = false;
let bridgeSocket = null;
let bridgeWsUrl = "";

let renderer = null;
let scene = null;
let camera = null;
let mixer = null;
let actions = {};
let activeAction = null;
let activeActionName = "";
let activeOneShotName = "";
let oneShotDoneForTurn = false;
let floorRingMat = null;
let floorRingMesh = null;

// Direct bone references for procedural <3 Hz RMS head nods & vertical eye-scale blink (scale Y -> 0.05)
let headBone = null;
let eyeBoneL = null;
let eyeBoneR = null;
let filteredSpeechRms = 0.0;
let nextIdleBlinkSec = 4.2;
let activeBlinkStartSec = -1.0;
const BLINK_DURATION_SEC = 0.21;

// Curved backlit chest projection state (1024x1024 offscreen canvas)
let chestCanvas = null;
let chestCtx = null;
let chestTexture = null;
let chestScreenMat = null;
let chestScreenMesh = null;
let chestOpacity = 0.0;
let lastChestRenderKey = "";
let painScaleStartSec = 0;
let lastChestMode = "OFF";

let baymaxCenterY = 0.96;
let baseCameraZ = 4.1;
let currentCameraZ = 4.1;
let targetCameraZ = 4.1;
let currentLookX = 0.0;
let targetLookX = 0.0;
let currentLookY = 0.93;
let targetLookY = 0.93;
let rafId = null;
let lastFrameTs = 0;
let elapsedSec = 0;
let sceneReady = false;

function isAnimationHalted() {
  return uiState.windowPaused || uiState.userMotionPaused;
}

function showFallback(reason) {
  sceneLoading.hidden = true;
  sceneFallbackReason.textContent = reason;
  sceneFallback.hidden = false;
  canvas.hidden = true;
}

function updateMotionButton() {
  btnMotion.setAttribute("aria-pressed", uiState.userMotionPaused ? "true" : "false");
  btnMotion.textContent = uiState.userMotionPaused ? "Resume animation" : "Pause animation";
}

function renderSingleFrame() {
  if (uiState.windowPaused || !renderer || !scene || !camera) {
    return;
  }
  renderer.render(scene, camera);
}

function stopLoop() {
  if (rafId !== null) {
    cancelAnimationFrame(rafId);
    rafId = null;
  }
}

function startLoopIfAllowed() {
  if (!sceneReady || isAnimationHalted() || rafId !== null) {
    return;
  }
  lastFrameTs = performance.now();
  rafId = requestAnimationFrame(animateFrame);
}

function canonicalizeChestScreen(rawScreen) {
  if (!rawScreen) {
    return { mode: "OFF" };
  }
  if (typeof rawScreen === "string") {
    const key = rawScreen.trim().toUpperCase();
    if (key === "SCAN") return { mode: "BODY_SCAN" };
    if (key === "BODY_SCAN" || key === "PAIN_SCALE" || key === "MEDICAL_DATA" || key === "MEDIA_GUIDE") {
      return { mode: key };
    }
    return { mode: "OFF" };
  }
  const rawMode = String(rawScreen.mode || "OFF").trim();
  const low = rawMode.toLowerCase();
  if (low === "off" || low === "none" || low === "clear") {
    return { mode: "OFF" };
  }
  if (low === "scan" || low === "body_scan") {
    return { ...rawScreen, mode: "BODY_SCAN" };
  }
  if (low === "pain_scale") {
    const hl =
      typeof rawScreen.pain_scale === "number"
        ? rawScreen.pain_scale
        : typeof uiState.highlight === "number"
        ? uiState.highlight
        : null;
    return { ...rawScreen, mode: "PAIN_SCALE", pain_scale: hl };
  }
  if (low === "bmi" || low === "summary" || low === "medical_data" || low === "error") {
    return { ...rawScreen, mode: "MEDICAL_DATA", submode: low };
  }
  if (low === "media_guide" || low === "wave" || low === "guide") {
    return { ...rawScreen, mode: "MEDIA_GUIDE", submode: low };
  }
  return { mode: "OFF" };
}

function resolveEffectiveChestScreen() {
  if (uiState.chest_screen) {
    const norm = canonicalizeChestScreen(uiState.chest_screen);
    if (norm.mode !== "OFF") {
      return norm;
    }
  }
  if (uiState.state === "looking" || uiState.state === "scanning") {
    return { mode: "BODY_SCAN" };
  }
  if (uiState.state === "pain_scale") {
    return { mode: "PAIN_SCALE", pain_scale: uiState.highlight };
  }
  if (uiState.state === "error" || uiState.state === "low_battery") {
    return { mode: "MEDICAL_DATA", submode: "error" };
  }
  return { mode: "OFF" };
}

function wrapCanvasText(ctx, text, maxWidth, maxLines) {
  const words = String(text || "").trim().split(/\s+/).filter(Boolean);
  if (words.length === 0) {
    return [];
  }
  const lines = [];
  let current = words[0];
  for (let i = 1; i < words.length; i += 1) {
    const candidate = `${current} ${words[i]}`;
    if (ctx.measureText(candidate).width <= maxWidth) {
      current = candidate;
    } else {
      lines.push(current);
      if (lines.length >= maxLines) {
        return lines;
      }
      current = words[i];
    }
  }
  if (lines.length < maxLines) {
    lines.push(current);
  }
  return lines;
}

function drawRoundedRectPath(ctx, x, y, w, h, r) {
  ctx.beginPath();
  ctx.moveTo(x + r, y);
  ctx.lineTo(x + w - r, y);
  ctx.quadraticCurveTo(x + w, y, x + w, y + r);
  ctx.lineTo(x + w, y + h - r);
  ctx.quadraticCurveTo(x + w, y + h, x + w - r, y + h);
  ctx.lineTo(x + r, y + h);
  ctx.quadraticCurveTo(x, y + h, x, y + h - r);
  ctx.lineTo(x, y + r);
  ctx.quadraticCurveTo(x, y, x + r, y);
  ctx.closePath();
}

function drawBacklitGlow(ctx, x, y, w, h, radius) {
  // Design Bible Section 3B: Warm cream #FFF9EE backlit subsurface glow through thin vinyl
  ctx.save();
  for (let i = 0; i < 3; i += 1) {
    const pad = (2 - i) * 16;
    ctx.shadowColor = "rgba(255, 249, 238, 0.96)";
    ctx.shadowBlur = 34 + pad;
    ctx.fillStyle = i === 2 ? "rgba(255, 249, 238, 0.98)" : "rgba(255, 249, 238, 0.48)";
    drawRoundedRectPath(ctx, x - pad * 0.45, y - pad * 0.45, w + pad * 0.9, h + pad * 0.9, radius + pad * 0.35);
    ctx.fill();
  }
  ctx.restore();
}

function applyFeatheredEmissionMask(ctx) {
  // Design Bible Section 3B: 15-22% soft feathered alpha falloff so zero hard rectangular edges appear
  ctx.save();
  ctx.globalCompositeOperation = "destination-in";
  const grad = ctx.createRadialGradient(256, 256, 150, 256, 256, 254);
  grad.addColorStop(0.0, "rgba(255, 255, 255, 1.0)");
  grad.addColorStop(0.76, "rgba(255, 255, 255, 0.98)");
  grad.addColorStop(0.90, "rgba(255, 255, 255, 0.55)");
  grad.addColorStop(1.0, "rgba(255, 255, 255, 0.0)");
  ctx.fillStyle = grad;
  ctx.fillRect(0, 0, CHEST_BASE_SIZE, CHEST_BASE_SIZE);
  ctx.restore();
}

function drawHumanSilhouette(ctx, cx, topY, scale) {
  // Crisp anatomical human outline inspired by Big Hero 6 scan screen
  ctx.save();
  ctx.translate(cx, topY);
  ctx.scale(scale, scale);

  ctx.beginPath();
  // Head crown -> right side -> neck -> right shoulder -> right arm & hand -> torso -> right leg -> inner groin -> left leg -> left torso -> left arm -> neck -> head
  ctx.moveTo(0, 0);
  ctx.bezierCurveTo(18, 0, 24, 14, 21, 30);
  ctx.bezierCurveTo(19, 40, 14, 46, 13, 52);
  ctx.lineTo(15, 62);
  // Right shoulder & outer arm
  ctx.bezierCurveTo(36, 66, 48, 76, 56, 102);
  ctx.lineTo(74, 168);
  ctx.bezierCurveTo(84, 178, 88, 192, 82, 200);
  ctx.bezierCurveTo(78, 206, 70, 204, 64, 194);
  ctx.lineTo(54, 174);
  // Inner right arm -> waist -> hip
  ctx.lineTo(42, 118);
  ctx.bezierCurveTo(38, 142, 34, 166, 39, 198);
  // Outer right leg -> foot
  ctx.lineTo(44, 272);
  ctx.lineTo(48, 336);
  ctx.bezierCurveTo(54, 348, 52, 356, 40, 356);
  ctx.lineTo(24, 354);
  ctx.lineTo(20, 336);
  ctx.lineTo(14, 266);
  ctx.lineTo(6, 214);
  // Center crotch -> inner left leg
  ctx.quadraticCurveTo(0, 210, -6, 214);
  ctx.lineTo(-14, 266);
  ctx.lineTo(-20, 336);
  ctx.lineTo(-24, 354);
  ctx.lineTo(-40, 356);
  ctx.bezierCurveTo(-52, 356, -54, 348, -48, 336);
  ctx.lineTo(-44, 272);
  ctx.lineTo(-39, 198);
  // Left waist -> inner left arm
  ctx.bezierCurveTo(-34, 166, -38, 142, -42, 118);
  ctx.lineTo(-54, 174);
  ctx.lineTo(-64, 194);
  ctx.bezierCurveTo(-70, 204, -78, 206, -82, 200);
  ctx.bezierCurveTo(-88, 192, -84, 178, -74, 168);
  ctx.lineTo(-56, 102);
  ctx.bezierCurveTo(-48, 76, -36, 66, -15, 62);
  ctx.lineTo(-13, 52);
  ctx.bezierCurveTo(-14, 46, -19, 40, -21, 30);
  ctx.bezierCurveTo(-24, 14, -18, 0, 0, 0);
  ctx.closePath();

  ctx.fillStyle = "#FFFFFF";
  ctx.fill();
  ctx.lineWidth = 3.2;
  ctx.strokeStyle = "#3A3835";
  ctx.lineJoin = "round";
  ctx.stroke();
  ctx.restore();
}

function drawPainFace(ctx, cx, cy, r, level, isSelected) {
  const fills = [
    "#F6E055",
    "#F6E15B",
    "#F5DF5D",
    "#F4DC59",
    "#F3D655",
    "#F2B660",
    "#F1AA52",
    "#EF9D48",
    "#E45446",
    "#DC4336",
  ];

  ctx.save();
  if (isSelected) {
    ctx.beginPath();
    ctx.arc(cx, cy, r + 6, 0, Math.PI * 2);
    ctx.fillStyle = "rgba(15, 118, 110, 0.14)";
    ctx.fill();
    ctx.lineWidth = 3.5;
    ctx.strokeStyle = level >= 7 ? "#B91C1C" : "#0F766E";
    ctx.stroke();
  }

  ctx.beginPath();
  ctx.arc(cx, cy, r, 0, Math.PI * 2);
  ctx.fillStyle = fills[level - 1];
  ctx.fill();
  ctx.lineWidth = 3.2;
  ctx.strokeStyle = "#33302E";
  ctx.stroke();

  ctx.strokeStyle = "#2A2826";
  ctx.fillStyle = "#2A2826";
  ctx.lineWidth = 2.8;
  ctx.lineCap = "round";

  // Eyes
  if (level <= 7) {
    ctx.beginPath();
    ctx.arc(cx - r * 0.34, cy - r * 0.16, 2.8, 0, Math.PI * 2);
    ctx.arc(cx + r * 0.34, cy - r * 0.16, 2.8, 0, Math.PI * 2);
    ctx.fill();
  } else if (level === 8) {
    // Worried curved eyelids
    ctx.beginPath();
    ctx.arc(cx - r * 0.34, cy - r * 0.14, 5.5, Math.PI * 1.15, Math.PI * 1.85);
    ctx.stroke();
    ctx.beginPath();
    ctx.arc(cx + r * 0.34, cy - r * 0.14, 5.5, Math.PI * 1.15, Math.PI * 1.85);
    ctx.stroke();
  } else if (level === 9) {
    // Sad slanted brows + eyes + blue teardrop
    ctx.beginPath();
    ctx.moveTo(cx - r * 0.50, cy - r * 0.12);
    ctx.lineTo(cx - r * 0.16, cy - r * 0.28);
    ctx.moveTo(cx + r * 0.50, cy - r * 0.12);
    ctx.lineTo(cx + r * 0.16, cy - r * 0.28);
    ctx.stroke();
    // Teardrop
    ctx.beginPath();
    ctx.moveTo(cx + r * 0.42, cy - r * 0.04);
    ctx.quadraticCurveTo(cx + r * 0.56, cy + r * 0.16, cx + r * 0.42, cy + r * 0.22);
    ctx.quadraticCurveTo(cx + r * 0.28, cy + r * 0.16, cx + r * 0.42, cy - r * 0.04);
    ctx.fillStyle = "#7AD0FF";
    ctx.fill();
    ctx.lineWidth = 1.6;
    ctx.stroke();
    ctx.lineWidth = 2.8;
  } else {
    // Level 10: >< scrunched eyes
    ctx.beginPath();
    ctx.moveTo(cx - r * 0.48, cy - r * 0.30);
    ctx.lineTo(cx - r * 0.16, cy - r * 0.16);
    ctx.lineTo(cx - r * 0.48, cy - r * 0.02);
    ctx.moveTo(cx + r * 0.48, cy - r * 0.30);
    ctx.lineTo(cx + r * 0.16, cy - r * 0.16);
    ctx.lineTo(cx + r * 0.48, cy - r * 0.02);
    ctx.stroke();
  }

  // Mouths (progressive 1..10 expressions matching video 00:28: 1-3 smiles, 4 neutral, 5-8 frowns, 9 deep sad, 10 jagged grimace)
  ctx.beginPath();
  if (level === 1) {
    ctx.arc(cx, cy + r * 0.04, r * 0.46, 0.15 * Math.PI, 0.85 * Math.PI);
    ctx.closePath();
    ctx.fillStyle = "#FFFFFF";
    ctx.fill();
    ctx.stroke();
  } else if (level === 2) {
    ctx.arc(cx, cy + r * 0.02, r * 0.44, 0.18 * Math.PI, 0.82 * Math.PI);
    ctx.stroke();
  } else if (level === 3) {
    ctx.moveTo(cx - r * 0.34, cy + r * 0.22);
    ctx.quadraticCurveTo(cx, cy + r * 0.38, cx + r * 0.34, cy + r * 0.22);
    ctx.stroke();
  } else if (level === 4) {
    ctx.moveTo(cx - r * 0.34, cy + r * 0.28);
    ctx.lineTo(cx + r * 0.34, cy + r * 0.28);
    ctx.stroke();
  } else if (level === 5 || level === 6) {
    ctx.moveTo(cx - r * 0.32, cy + r * 0.33);
    ctx.quadraticCurveTo(cx, cy + r * 0.20, cx + r * 0.32, cy + r * 0.33);
    ctx.stroke();
  } else if (level === 7) {
    ctx.moveTo(cx - r * 0.36, cy + r * 0.36);
    ctx.quadraticCurveTo(cx, cy + r * 0.14, cx + r * 0.36, cy + r * 0.36);
    ctx.stroke();
  } else if (level === 8) {
    ctx.moveTo(cx - r * 0.38, cy + r * 0.40);
    ctx.quadraticCurveTo(cx, cy + r * 0.10, cx + r * 0.38, cy + r * 0.40);
    ctx.stroke();
  } else if (level === 9) {
    ctx.arc(cx, cy + r * 0.56, r * 0.38, 1.18 * Math.PI, 1.82 * Math.PI);
    ctx.stroke();
  } else {
    // Level 10: jagged distressed grimace mouth (00:28 video reference)
    const y0 = cy + r * 0.30;
    const w = r * 0.38;
    ctx.moveTo(cx - w, y0 + 4);
    ctx.lineTo(cx - w * 0.5, y0 - 4);
    ctx.lineTo(cx, y0 + 4);
    ctx.lineTo(cx + w * 0.5, y0 - 4);
    ctx.lineTo(cx + w, y0 + 4);
    ctx.stroke();
  }

  // Numeral beneath each face (clean clearance below highlight ring)
  ctx.fillStyle = isSelected ? (level >= 7 ? "#B91C1C" : "#0F766E") : "#2A2826";
  ctx.font = isSelected ? '700 22px "Segoe UI", sans-serif' : '600 20px "Segoe UI", sans-serif';
  ctx.textAlign = "center";
  ctx.textBaseline = "top";
  ctx.fillText(String(level), cx, cy + r + (isSelected ? 10 : 8));
  ctx.restore();
}

function renderChestScreenCanvas(screenCfg, animTime) {
  if (!chestCtx || !chestTexture) {
    return;
  }
  const mode = screenCfg.mode || "OFF";
  if (mode !== lastChestMode) {
    lastChestMode = mode;
    if (mode === "PAIN_SCALE") {
      painScaleStartSec = animTime;
    }
  }
  const painElapsed = isAnimationHalted() ? 99.0 : Math.max(0, animTime - painScaleStartSec);
  const painAnimating = mode === "PAIN_SCALE" && !isAnimationHalted() && painElapsed < 1.55;
  const animated = !isAnimationHalted() && (mode === "BODY_SCAN" || mode === "MEDIA_GUIDE" || painAnimating);
  const key = animated
    ? `${mode}:${Math.floor(animTime * 28)}:${screenCfg.pain_scale ?? ""}`
    : JSON.stringify(screenCfg);
  if (key === lastChestRenderKey) {
    return;
  }
  lastChestRenderKey = key;

  const ctx = chestCtx;
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  ctx.clearRect(0, 0, CHEST_TEX_SIZE, CHEST_TEX_SIZE);
  if (mode === "OFF") {
    chestTexture.needsUpdate = true;
    return;
  }

  // Render at crisp 2x resolution onto the 1024x1024 CanvasTexture backing store
  ctx.save();
  ctx.scale(CHEST_TEX_SIZE / CHEST_BASE_SIZE, CHEST_TEX_SIZE / CHEST_BASE_SIZE);

  if (mode === "BODY_SCAN") {
    drawBacklitGlow(ctx, 134, 48, 244, 416, 48);
    drawHumanSilhouette(ctx, 256, 78, 0.96);

    const sweepFrac = isAnimationHalted() ? 0.45 : 0.5 + 0.5 * Math.sin(animTime * 2.4);
    const sweepY = 82 + sweepFrac * 340;
    const grad = ctx.createLinearGradient(0, sweepY - 22, 0, sweepY + 22);
    grad.addColorStop(0, "rgba(15, 118, 110, 0)");
    grad.addColorStop(0.5, "rgba(15, 118, 110, 0.28)");
    grad.addColorStop(1, "rgba(15, 118, 110, 0)");
    ctx.fillStyle = grad;
    ctx.fillRect(156, sweepY - 22, 200, 44);
    ctx.fillStyle = "rgba(15, 118, 110, 0.72)";
    ctx.fillRect(164, sweepY - 1.5, 184, 3);
  } else if (mode === "PAIN_SCALE") {
    // 2x5 yellow->orange->red pain scale 1..10 with sequential blue-disc pop-in & active highlight
    drawBacklitGlow(ctx, 38, 114, 436, 286, 30);
    const selected =
      typeof screenCfg.pain_scale === "number" && screenCfg.pain_scale >= 1 && screenCfg.pain_scale <= 10
        ? Math.round(screenCfg.pain_scale)
        : null;
    const cols = 5;
    const startX = 90;
    const stepX = 83;
    const rowY = [184, 314];
    for (let i = 0; i < 10; i += 1) {
      const level = i + 1;
      const col = i % cols;
      const row = Math.floor(i / cols);
      const cx = startX + col * stepX;
      const cy = rowY[row];

      const localT = (painElapsed - i * 0.11) / 0.26;
      if (localT <= 0) {
        continue;
      }
      if (localT < 0.5) {
        const p = localT / 0.5;
        const scaleX = Math.max(0.18, Math.sin(p * Math.PI * 0.5) * 0.92);
        const scaleY = 0.55 + 0.45 * p;
        ctx.save();
        ctx.translate(cx, cy);
        ctx.scale(scaleX, scaleY);
        ctx.beginPath();
        ctx.arc(0, 0, 31, 0, Math.PI * 2);
        ctx.fillStyle = "#6EA8E5";
        ctx.fill();
        ctx.restore();
      } else {
        const p = Math.min(1, (localT - 0.5) / 0.5);
        const bounce = p < 1 ? 0.88 + 0.20 * Math.sin(p * Math.PI) + 0.12 * p : 1.0;
        ctx.save();
        ctx.translate(cx, cy);
        ctx.scale(bounce, bounce);
        ctx.translate(-cx, -cy);
        drawPainFace(ctx, cx, cy, 31, level, selected === level && p >= 0.95);
        ctx.restore();
      }
    }
  } else if (mode === "MEDICAL_DATA") {
    const sub = screenCfg.submode || "";
    if (screenCfg.alert === true) {
      // Emergency visual alert (Design Bible Section 5B: clear visual escalation 112/119)
      drawBacklitGlow(ctx, 48, 86, 416, 340, 36);
      ctx.fillStyle = "#B91C1C";
      drawRoundedRectPath(ctx, 84, 114, 344, 44, 12);
      ctx.fill();
      ctx.fillStyle = "#FFFFFF";
      ctx.font = '700 22px "Segoe UI", sans-serif';
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillText(String(screenCfg.title || "EMERGENCY 112 / 119"), 256, 136);

      const pts = Array.isArray(screenCfg.points) && screenCfg.points.length
        ? screenCfg.points
        : ["Call 112 or 119 immediately", "Go to nearest ER"];
      ctx.textAlign = "left";
      ctx.textBaseline = "top";
      ctx.font = '600 21px "Segoe UI", sans-serif';
      let cursorY = 180;
      for (let i = 0; i < Math.min(3, pts.length); i += 1) {
        ctx.fillStyle = "#B91C1C";
        ctx.beginPath();
        ctx.arc(94, cursorY + 12, 5.5, 0, Math.PI * 2);
        ctx.fill();
        ctx.fillStyle = "#1A1D21";
        const ptLines = wrapCanvasText(ctx, String(pts[i]), 316, 2);
        for (const pl of ptLines) {
          ctx.fillText(pl, 110, cursorY);
          cursorY += 28;
        }
        cursorY += 10;
      }
    } else if (sub === "bmi" || typeof screenCfg.bmi === "number") {
      drawBacklitGlow(ctx, 116, 48, 280, 416, 40);
      drawHumanSilhouette(ctx, 256, 66, 0.78);
      const bmiValid =
        typeof screenCfg.bmi === "number" && Number.isFinite(screenCfg.bmi) && screenCfg.bmi > 0;
      const bmiText = bmiValid ? screenCfg.bmi.toFixed(1) : "--";
      const unitText = String(screenCfg.unit || "kg/m^2");

      ctx.fillStyle = "#0F766E";
      ctx.font = '700 34px "Segoe UI", sans-serif';
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillText(`BMI ${bmiText}`, 256, 390);

      ctx.fillStyle = "#4A5568";
      ctx.font = '600 20px "Segoe UI", sans-serif';
      ctx.fillText(unitText, 256, 424);
    } else if (sub === "error") {
      drawBacklitGlow(ctx, 136, 136, 240, 240, 56);
      ctx.beginPath();
      ctx.arc(256, 242, 62, 0, Math.PI * 2);
      ctx.fillStyle = "#FEE2E2";
      ctx.fill();
      ctx.lineWidth = 5;
      ctx.strokeStyle = "#B91C1C";
      ctx.stroke();

      ctx.fillStyle = "#B91C1C";
      ctx.font = '700 66px "Segoe UI", sans-serif';
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillText("!", 256, 244);

      ctx.font = '600 22px "Segoe UI", sans-serif';
      ctx.fillText("Low battery / check", 256, 336);
    } else {
      drawBacklitGlow(ctx, 48, 86, 416, 340, 32);
      const title = String(screenCfg.title || "Medical Summary").trim();
      const rawPoints = Array.isArray(screenCfg.points) ? screenCfg.points : [];

      ctx.fillStyle = "#0F766E";
      drawRoundedRectPath(ctx, 84, 118, 344, 6, 3);
      ctx.fill();

      ctx.font = '700 24px "Segoe UI", sans-serif';
      ctx.textAlign = "left";
      ctx.textBaseline = "top";
      const titleLines = wrapCanvasText(ctx, title, 344, 2);
      let cursorY = 138;
      for (const tl of titleLines) {
        ctx.fillText(tl, 84, cursorY);
        cursorY += 30;
      }

      cursorY += 12;
      ctx.font = '500 20px "Segoe UI", sans-serif';
      for (let i = 0; i < Math.min(3, rawPoints.length); i += 1) {
        const ptLines = wrapCanvasText(ctx, String(rawPoints[i] || ""), 316, 2);
        if (ptLines.length === 0) {
          continue;
        }
        ctx.fillStyle = "#0F766E";
        ctx.beginPath();
        ctx.arc(94, cursorY + 11, 5, 0, Math.PI * 2);
        ctx.fill();

        ctx.fillStyle = "#1A1D21";
        for (const pl of ptLines) {
          ctx.fillText(pl, 110, cursorY);
          cursorY += 26;
        }
        cursorY += 10;
      }
    }
  } else if (mode === "MEDIA_GUIDE") {
    // Design Bible Section 3A: clean flat-vector self-care / breathing guide pictogram
    drawBacklitGlow(ctx, 88, 96, 336, 320, 44);
    const title = String(screenCfg.title || "Slow Breathing Guide").trim();
    const cycle = isAnimationHalted() ? 0.5 : (animTime % 10.0) / 10.0;
    const inhaling = cycle < 0.4;
    const phaseProg = inhaling ? cycle / 0.4 : 1.0 - (cycle - 0.4) / 0.6;
    const radius = 44 + 42 * phaseProg;

    ctx.beginPath();
    ctx.arc(256, 232, 92, 0, Math.PI * 2);
    ctx.strokeStyle = "rgba(15, 118, 110, 0.25)";
    ctx.lineWidth = 4;
    ctx.stroke();

    ctx.beginPath();
    ctx.arc(256, 232, radius, 0, Math.PI * 2);
    ctx.fillStyle = "rgba(15, 118, 110, 0.16)";
    ctx.fill();
    ctx.strokeStyle = "#0F766E";
    ctx.lineWidth = 4;
    ctx.stroke();

    ctx.fillStyle = "#1A1D21";
    ctx.font = '700 22px "Segoe UI", sans-serif';
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText(inhaling ? "Inhale 4s" : "Exhale 6s", 256, 232);

    ctx.fillStyle = "#4A5568";
    ctx.font = '600 20px "Segoe UI", sans-serif';
    ctx.fillText(title, 256, 356);
  }

  applyFeatheredEmissionMask(ctx);
  ctx.restore();
  chestTexture.needsUpdate = true;
}

function updateFraming(snap = false) {
  if (!camera || !renderer) {
    return;
  }
  const width = Math.max(1, window.innerWidth);
  const height = Math.max(1, window.innerHeight);
  const aspect = width / height;
  camera.aspect = aspect;

  const fovRad = THREE.MathUtils.degToRad(camera.fov);
  const fitHeightZ = 1.38 / Math.tan(fovRad / 2);
  const fitWidthZ = 1.05 / (Math.tan(fovRad / 2) * Math.max(0.65, aspect));
  baseCameraZ = Math.max(3.45, fitHeightZ, fitWidthZ);

  const drawerActiveDesktop = uiState.health_panel_open && width > 900;
  targetLookX = drawerActiveDesktop ? 0.56 : 0.0;

  // Gently push camera closer toward Baymax's chest when diagnostic projection is active
  const effScreen = resolveEffectiveChestScreen();
  const focusChest = !uiState.health_panel_open && effScreen.mode !== "OFF";
  targetCameraZ = focusChest ? baseCameraZ * 0.86 : baseCameraZ;
  targetLookY = focusChest ? baymaxCenterY + 0.08 : baymaxCenterY - 0.03;

  if (snap || isAnimationHalted()) {
    currentLookX = targetLookX;
    currentLookY = targetLookY;
    currentCameraZ = targetCameraZ;
  }
  camera.position.set(currentLookX * 0.35, baymaxCenterY + 0.14, currentCameraZ);
  camera.lookAt(currentLookX, currentLookY, 0);
  camera.updateProjectionMatrix();

  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  renderer.setSize(width, height, false);
  renderSingleFrame();
}

function playClip(clipName, { once = false, timeScale = 1.0 } = {}) {
  if (!mixer) {
    return;
  }
  const nextAction = actions[clipName] || actions.Speaking || actions.Idle;
  if (!nextAction) {
    return;
  }
  const resolvedName = nextAction.getClip().name;
  if (activeAction === nextAction && activeActionName === resolvedName) {
    nextAction.setEffectiveTimeScale(timeScale);
    return;
  }
  nextAction.reset();
  if (once) {
    nextAction.setLoop(THREE.LoopOnce, 1);
    nextAction.clampWhenFinished = true;
    activeOneShotName = resolvedName;
  } else {
    nextAction.setLoop(THREE.LoopRepeat, Infinity);
    nextAction.clampWhenFinished = false;
    activeOneShotName = "";
  }
  nextAction.setEffectiveTimeScale(timeScale);
  nextAction.setEffectiveWeight(1);
  nextAction.play();
  if (activeAction && activeAction !== nextAction) {
    // Slow-in air-filled inertia cross-fade (0.48s)
    activeAction.crossFadeTo(nextAction, isAnimationHalted() ? 0.01 : 0.48, false);
  }
  activeAction = nextAction;
  activeActionName = resolvedName;
  if (isAnimationHalted()) {
    mixer.update(0.02);
    renderSingleFrame();
  }
}

function selectAnimationForState(stateName) {
  const meta = STATE_META[stateName] || STATE_META.idle;
  if (floorRingMat) {
    floorRingMat.color.setHex(meta.ringColor);
    floorRingMat.opacity = meta.ringOpacity;
  }
  if (!mixer) {
    return;
  }
  if (stateName === "speaking") {
    const gestureKey = typeof uiState.gesture === "string" ? uiState.gesture.toLowerCase() : "";
    const isOneShot = ONE_SHOT_GESTURES.has(gestureKey);
    if (isOneShot && oneShotDoneForTurn) {
      playClip("Speaking", { once: false, timeScale: 1.0 });
      return;
    }
    const desiredClip = GESTURE_CLIPS[gestureKey] || "Speaking";
    playClip(desiredClip, { once: isOneShot, timeScale: 1.0 });
    return;
  }
  oneShotDoneForTurn = false;
  playClip(meta.clip, { once: Boolean(meta.once), timeScale: meta.timeScale ?? 1.0 });
}

function syncChestScreenImmediate() {
  const effScreen = resolveEffectiveChestScreen();
  const active = effScreen.mode !== "OFF";
  if (active) {
    renderChestScreenCanvas(effScreen, elapsedSec);
  } else {
    lastChestMode = "OFF";
  }
  if (chestScreenMat) {
    if (isAnimationHalted()) {
      chestOpacity = active ? 0.94 : 0.0;
      chestScreenMat.opacity = chestOpacity;
      if (chestScreenMesh) {
        chestScreenMesh.visible = chestOpacity > 0.01;
      }
      renderSingleFrame();
    }
  }
}

function applyProceduralKinesics(dt) {
  // 1. < 3 Hz low-pass RMS audio head nods during Speaking (Design Bible Section 2B: pitch +-2.5 deg)
  const rawRms =
    uiState.state === "speaking"
      ? uiState.speech_rms > 0.005
        ? uiState.speech_rms
        : 0.28 + 0.22 * Math.abs(Math.sin(elapsedSec * 4.4))
      : 0.0;
  const cutoffHz = 2.4; // strictly < 3 Hz low-pass
  const alpha = 1.0 - Math.exp(-2.0 * Math.PI * cutoffHz * dt);
  filteredSpeechRms += (rawRms - filteredSpeechRms) * alpha;
  if (headBone && filteredSpeechRms > 0.002) {
    const nodRad = THREE.MathUtils.degToRad((filteredSpeechRms - 0.25) * 4.2);
    headBone.rotation.x += Math.max(-0.045, Math.min(0.045, nodRad));
  }

  // 2. Canon vertical eye-scale blink (scale Y -> 0.05) overrides per state
  if (eyeBoneL && eyeBoneR) {
    if (uiState.state === "scanning" || uiState.state === "looking") {
      // Section 2B: zero blink during vertical sensor sweep
      eyeBoneL.scale.y = 1.0;
      eyeBoneR.scale.y = 1.0;
    } else if (uiState.state === "low_battery" || uiState.state === "error") {
      eyeBoneL.scale.y = Math.min(eyeBoneL.scale.y, 0.55);
      eyeBoneR.scale.y = Math.min(eyeBoneR.scale.y, 0.55);
    } else if (uiState.state === "idle") {
      if (activeBlinkStartSec < 0 && elapsedSec >= nextIdleBlinkSec) {
        activeBlinkStartSec = elapsedSec;
      }
      if (activeBlinkStartSec >= 0) {
        const u = (elapsedSec - activeBlinkStartSec) / BLINK_DURATION_SEC;
        if (u >= 1.0) {
          activeBlinkStartSec = -1.0;
          nextIdleBlinkSec = elapsedSec + 3.5 + Math.random() * 2.5;
        } else {
          // Symmetric collapse toward horizontal connecting line (scale Y -> 0.05)
          const blinkFactor = 1.0 - 0.95 * Math.sin(u * Math.PI);
          eyeBoneL.scale.y = Math.min(eyeBoneL.scale.y, blinkFactor);
          eyeBoneR.scale.y = Math.min(eyeBoneR.scale.y, blinkFactor);
        }
      }
    }
  }
}

function animateFrame(now) {
  rafId = null;
  if (!sceneReady || isAnimationHalted()) {
    return;
  }
  const dt = Math.min(0.05, Math.max(0, (now - lastFrameTs) / 1000));
  lastFrameTs = now;
  elapsedSec += dt;

  if (mixer) {
    mixer.update(dt);
  }
  applyProceduralKinesics(dt);

  // Smooth camera shift for Health History drawer and backlit chest focus
  const lerpStep = Math.min(1, dt * 5.8);
  let camMoved = false;
  if (Math.abs(targetLookX - currentLookX) > 0.001) {
    currentLookX += (targetLookX - currentLookX) * lerpStep;
    camMoved = true;
  }
  if (Math.abs(targetLookY - currentLookY) > 0.001) {
    currentLookY += (targetLookY - currentLookY) * lerpStep;
    camMoved = true;
  }
  if (Math.abs(targetCameraZ - currentCameraZ) > 0.002) {
    currentCameraZ += (targetCameraZ - currentCameraZ) * lerpStep;
    camMoved = true;
  }
  if (camMoved) {
    camera.position.set(currentLookX * 0.35, baymaxCenterY + 0.14, currentCameraZ);
    camera.lookAt(currentLookX, currentLookY, 0);
  }

  // Curved backlit chest projection: fade-in 0.4s, fade-out 0.5s (Design Bible Section 3C)
  const effScreen = resolveEffectiveChestScreen();
  let targetOpacity = effScreen.mode !== "OFF" ? 0.94 : 0.0;
  if (effScreen.mode !== "OFF" && (uiState.state === "low_battery" || uiState.state === "error")) {
    targetOpacity *= 0.58 + 0.22 * Math.sin(elapsedSec * 7.0);
  }
  if (effScreen.mode !== "OFF") {
    renderChestScreenCanvas(effScreen, elapsedSec);
  } else {
    lastChestMode = "OFF";
  }
  if (chestScreenMat && chestScreenMesh) {
    const step = targetOpacity > chestOpacity ? dt / 0.4 : dt / 0.5;
    if (Math.abs(targetOpacity - chestOpacity) <= step) {
      chestOpacity = targetOpacity;
    } else {
      chestOpacity += Math.sign(targetOpacity - chestOpacity) * step;
    }
    chestScreenMat.opacity = chestOpacity;
    chestScreenMesh.visible = chestOpacity > 0.01;
  }

  // Subtle state-reactive studio floor ring motion (MOTION 2)
  if (floorRingMesh && floorRingMat) {
    const meta = STATE_META[uiState.state] || STATE_META.idle;
    if (uiState.state === "listening" || uiState.state === "speaking") {
      const pulse = 1.0 + 0.06 * Math.sin(elapsedSec * 3.4);
      floorRingMesh.scale.set(pulse, pulse, 1);
      floorRingMat.opacity = meta.ringOpacity * (0.78 + 0.22 * Math.sin(elapsedSec * 3.4));
    } else if (uiState.state === "looking") {
      const pulse = 1.0 + 0.05 * Math.sin(elapsedSec * 4.5);
      floorRingMesh.scale.set(pulse, pulse, 1);
      floorRingMat.opacity = meta.ringOpacity * (0.76 + 0.24 * Math.sin(elapsedSec * 4.5));
    } else if (uiState.state === "error") {
      const pulse = 1.0 + 0.04 * Math.sin(elapsedSec * 5.0);
      floorRingMesh.scale.set(pulse, pulse, 1);
    } else {
      floorRingMesh.scale.set(1, 1, 1);
      floorRingMat.opacity = meta.ringOpacity;
    }
  }

  renderSingleFrame();
  rafId = requestAnimationFrame(animateFrame);
}

function initChestScreenTexture() {
  chestCanvas = document.createElement("canvas");
  chestCanvas.width = CHEST_TEX_SIZE;
  chestCanvas.height = CHEST_TEX_SIZE;
  chestCtx = chestCanvas.getContext("2d");

  chestTexture = new THREE.CanvasTexture(chestCanvas);
  chestTexture.colorSpace = THREE.SRGBColorSpace;
  chestTexture.flipY = false;
  chestTexture.anisotropy = 4;

  chestScreenMat = new THREE.MeshBasicMaterial({
    map: chestTexture,
    transparent: true,
    opacity: 0.0,
    depthWrite: false,
    polygonOffset: true,
    polygonOffsetFactor: -2,
    polygonOffsetUnits: -2,
    toneMapped: false,
  });
}

function initThreeStudio() {
  try {
    renderer = new THREE.WebGLRenderer({
      canvas,
      antialias: true,
      alpha: false,
      powerPreference: "low-power",
    });
  } catch (_err) {
    showFallback("WebGL could not start on this display. Voice controls and health history remain active.");
    return;
  }

  renderer.outputColorSpace = THREE.SRGBColorSpace;
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 0.98;

  // Design Bible Section 1C: clean clinical cyclorama #F4F6F9
  scene = new THREE.Scene();
  scene.background = new THREE.Color(0xf4f6f9);
  scene.fog = new THREE.Fog(0xf4f6f9, 9.5, 22.0);

  camera = new THREE.PerspectiveCamera(34, window.innerWidth / Math.max(1, window.innerHeight), 0.1, 40);

  const pmrem = new THREE.PMREMGenerator(renderer);
  const envTexture = pmrem.fromScene(new RoomEnvironment(), 0.04).texture;
  scene.environment = envTexture;
  if ("environmentIntensity" in scene) {
    scene.environmentIntensity = 0.55;
  }
  pmrem.dispose();

  const hemi = new THREE.HemisphereLight(0xffffff, 0xd8e0ec, 0.9);
  scene.add(hemi);

  const keyLight = new THREE.DirectionalLight(0xfffcf7, 1.35);
  keyLight.position.set(2.8, 4.2, 3.6);
  scene.add(keyLight);

  const fillLight = new THREE.DirectionalLight(0xe6eef8, 0.65);
  fillLight.position.set(-3.2, 2.2, 2.4);
  scene.add(fillLight);

  const rimLight = new THREE.DirectionalLight(0xffffff, 0.7);
  rimLight.position.set(0.3, 3.0, -3.4);
  scene.add(rimLight);

  const floorGeo = new THREE.CircleGeometry(6.5, 64);
  const floorMat = new THREE.MeshStandardMaterial({
    color: 0xe6ebf2,
    roughness: 0.92,
    metalness: 0.0,
  });
  const floorMesh = new THREE.Mesh(floorGeo, floorMat);
  floorMesh.rotation.x = -Math.PI / 2;
  floorMesh.position.y = -0.002;
  scene.add(floorMesh);

  const shadowCanvas = document.createElement("canvas");
  shadowCanvas.width = 128;
  shadowCanvas.height = 128;
  const ctx = shadowCanvas.getContext("2d");
  if (ctx) {
    const grad = ctx.createRadialGradient(64, 64, 10, 64, 64, 60);
    grad.addColorStop(0, "rgba(26, 29, 33, 0.22)");
    grad.addColorStop(0.6, "rgba(26, 29, 33, 0.08)");
    grad.addColorStop(1, "rgba(26, 29, 33, 0)");
    ctx.fillStyle = grad;
    ctx.fillRect(0, 0, 128, 128);
  }
  const shadowTex = new THREE.CanvasTexture(shadowCanvas);
  const shadowDisc = new THREE.Mesh(
    new THREE.PlaneGeometry(1.5, 1.5),
    new THREE.MeshBasicMaterial({ map: shadowTex, transparent: true, depthWrite: false })
  );
  shadowDisc.rotation.x = -Math.PI / 2;
  shadowDisc.position.y = 0.001;
  scene.add(shadowDisc);

  const ringGeo = new THREE.RingGeometry(0.66, 0.70, 72);
  floorRingMat = new THREE.MeshBasicMaterial({
    color: STATE_META.idle.ringColor,
    transparent: true,
    opacity: STATE_META.idle.ringOpacity,
    side: THREE.DoubleSide,
    depthWrite: false,
  });
  floorRingMesh = new THREE.Mesh(ringGeo, floorRingMat);
  floorRingMesh.rotation.x = -Math.PI / 2;
  floorRingMesh.position.y = 0.002;
  scene.add(floorRingMesh);

  initChestScreenTexture();

  const loader = new GLTFLoader();
  loader.load(
    "./assets/baymax.glb",
    (gltf) => {
      const model = gltf.scene;
      scene.add(model);

      model.traverse((obj) => {
        if (obj.isBone) {
          if (obj.name === "Head") headBone = obj;
          if (obj.name === "EyeBlink_L") eyeBoneL = obj;
          if (obj.name === "EyeBlink_R") eyeBoneR = obj;
        }
        if (obj.isMesh && obj.name === "ChestScreen_Mesh") {
          obj.material = chestScreenMat;
          obj.renderOrder = 2;
          obj.visible = false;
          chestScreenMesh = obj;
          return;
        }
        // Design Bible Section 1C: enforce MAT_Baymax_Vinyl albedo <= 0.88 + subtle Fresnel rim darkening
        if (obj.isMesh && obj.material) {
          const matList = Array.isArray(obj.material) ? obj.material : [obj.material];
          for (const mat of matList) {
            if (mat && (mat.name === "MAT_Baymax_Vinyl" || mat.name === "Vinyl_White")) {
              if (mat.color) {
                mat.color.r = Math.min(mat.color.r, 0.86);
                mat.color.g = Math.min(mat.color.g, 0.86);
                mat.color.b = Math.min(mat.color.b, 0.88);
              }
              mat.onBeforeCompile = (shader) => {
                shader.fragmentShader = shader.fragmentShader.replace(
                  "#include <dithering_fragment>",
                  `
                  float baymaxFresnel = pow(1.0 - clamp(abs(dot(normalize(vNormal), normalize(vViewPosition))), 0.0, 1.0), 2.1);
                  gl_FragColor.rgb *= mix(1.0, 0.85, baymaxFresnel);
                  #include <dithering_fragment>
                  `
                );
              };
              mat.needsUpdate = true;
            }
          }
        }
      });

      const box = new THREE.Box3().setFromObject(model);
      const center = new THREE.Vector3();
      box.getCenter(center);
      model.position.x -= center.x;
      model.position.z -= center.z;
      model.position.y -= box.min.y;
      baymaxCenterY = Math.max(0.5, (box.max.y - box.min.y) * 0.5);

      mixer = new THREE.AnimationMixer(model);
      mixer.addEventListener("finished", (evt) => {
        if (!evt || !evt.action) {
          return;
        }
        const finishedName = evt.action.getClip().name;
        if (activeOneShotName && finishedName === activeOneShotName) {
          activeOneShotName = "";
          oneShotDoneForTurn = true;
          const fallbackClip = uiState.state === "speaking" ? "Speaking" : "Idle";
          playClip(fallbackClip, { once: false });
        }
      });
      actions = {};
      for (const clip of gltf.animations) {
        const action = mixer.clipAction(clip);
        action.setLoop(THREE.LoopRepeat, Infinity);
        actions[clip.name] = action;
      }

      sceneReady = true;
      sceneLoading.hidden = true;
      sceneFallback.hidden = true;
      selectAnimationForState(uiState.state);
      syncChestScreenImmediate();
      updateFraming(true);
      startLoopIfAllowed();
    },
    undefined,
    () => {
      showFallback("Could not load assets/baymax.glb. Voice controls and health history remain active.");
    }
  );
}

function formatTimestamp(isoTs) {
  const cleaned = String(isoTs || "").trim();
  if (!cleaned) {
    return "Unknown time";
  }
  const dt = new Date(cleaned);
  if (Number.isNaN(dt.getTime())) {
    return cleaned;
  }
  return dt.toLocaleString(undefined, {
    month: "short",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  });
}

function painSeverity(painScale) {
  const val = Math.max(0, Math.min(10, Number(painScale) || 0));
  if (val <= 3) {
    return { val, cls: "pain-tag-low" };
  }
  if (val <= 6) {
    return { val, cls: "pain-tag-medium" };
  }
  return { val, cls: "pain-tag-high" };
}

function renderHealthDrawer() {
  const open = Boolean(uiState.health_panel_open);
  healthDrawer.hidden = !open;
  appShell.classList.toggle("drawer-open", open);
  updateFraming(false);

  const entries = Array.isArray(uiState.health_logs) ? uiState.health_logs : [];
  drawerTitle.textContent = `Health History (${entries.length})`;

  drawerLoading.hidden = true;
  drawerEmpty.hidden = true;
  drawerError.hidden = true;
  logList.innerHTML = "";
  drawerFooter.hidden = true;

  if (!open) {
    return;
  }

  if (uiState.health_logs_loading) {
    drawerLoading.hidden = false;
    return;
  }

  if (uiState.health_logs_error) {
    drawerErrorText.textContent = String(uiState.health_logs_error);
    drawerError.hidden = false;
    return;
  }

  if (entries.length === 0) {
    drawerEmpty.hidden = false;
    return;
  }

  const totalPages = Math.max(1, Math.ceil(entries.length / PAGE_SIZE));
  uiState.page = Math.max(0, Math.min(totalPages - 1, uiState.page));
  const start = uiState.page * PAGE_SIZE;
  const pageItems = entries.slice(start, start + PAGE_SIZE);

  for (const entry of pageItems) {
    const li = document.createElement("li");
    li.className = "log-card";

    const top = document.createElement("div");
    top.className = "log-card-top";

    const timeEl = document.createElement("span");
    timeEl.className = "log-time";
    timeEl.textContent = formatTimestamp(entry.timestamp);

    const pain = painSeverity(entry.pain_scale);
    const painEl = document.createElement("span");
    painEl.className = `pain-tag ${pain.cls}`;
    painEl.textContent = `Pain ${pain.val}/10`;

    top.appendChild(timeEl);
    top.appendChild(painEl);

    const noteEl = document.createElement("p");
    noteEl.className = "log-note";
    noteEl.textContent = String(entry.note || "");

    li.appendChild(top);
    li.appendChild(noteEl);
    logList.appendChild(li);
  }

  if (totalPages > 1) {
    drawerFooter.hidden = false;
    pagerStatus.textContent = `Page ${uiState.page + 1} of ${totalPages}`;
    btnPrevPage.disabled = uiState.page <= 0;
    btnNextPage.disabled = uiState.page >= totalPages - 1;
  }
}

function renderChatForm() {
  if (!chatForm || !chatInput || !chatSubmit) {
    return;
  }
  chatForm.hidden = !uiState.can_chat;
  const busy =
    chatSubmitInFlight ||
    uiState.chat_busy ||
    uiState.state === "listening" ||
    uiState.state === "looking" ||
    uiState.state === "thinking";
  chatInput.disabled = busy;
  chatSubmit.disabled = busy;
  chatSubmit.textContent = busy ? "..." : "Send";
}

function renderStatusBar() {
  const key = STATE_META[uiState.state] ? uiState.state : "idle";
  const meta = STATE_META[key];
  statusBar.dataset.state = key;
  stateLabel.textContent = meta.label;
  const text =
    uiState.subtitle && uiState.subtitle.trim()
      ? uiState.subtitle.trim()
      : key === "idle"
      ? uiState.can_chat
        ? 'Ask Baymax anything below, or say "Hey Baymax".'
        : 'Say "Hey Baymax" whenever you need assistance.'
      : meta.label;
  subtitleText.textContent = text;
  subtitleText.classList.toggle("long-reply", text.length > 90 || text.includes("\n"));
  renderChatForm();
}

function applyState(snapshot) {
  if (!snapshot || typeof snapshot !== "object") {
    return;
  }
  const prevLogsKey = JSON.stringify(uiState.health_logs);
  const prevState = uiState.state;
  const prevGesture = uiState.gesture;
  const prevSubtitle = uiState.subtitle;

  uiState.state = snapshot.state || "idle";
  uiState.subtitle = snapshot.subtitle || "";
  uiState.visible = Boolean(snapshot.visible);
  uiState.health_panel_open = Boolean(snapshot.health_panel_open);
  uiState.health_logs_loading = Boolean(snapshot.health_logs_loading);
  uiState.health_logs = Array.isArray(snapshot.health_logs) ? snapshot.health_logs : [];
  uiState.health_logs_error = snapshot.health_logs_error || null;
  uiState.chest_screen = snapshot.chest_screen || null;
  if ("highlight" in snapshot) {
    uiState.highlight = typeof snapshot.highlight === "number" ? snapshot.highlight : null;
  } else if (
    snapshot.chest_screen &&
    typeof snapshot.chest_screen === "object" &&
    typeof snapshot.chest_screen.pain_scale === "number"
  ) {
    uiState.highlight = snapshot.chest_screen.pain_scale;
  } else if (!snapshot.chest_screen) {
    uiState.highlight = null;
  }
  if (typeof snapshot.speech_rms === "number" && Number.isFinite(snapshot.speech_rms)) {
    uiState.speech_rms = Math.max(0, Math.min(1, snapshot.speech_rms));
  }
  uiState.gesture = snapshot.gesture || null;
  if (typeof snapshot.bridge_ws_url === "string" && snapshot.bridge_ws_url) {
    connectBridgeWebSocket(snapshot.bridge_ws_url);
  }
  if (typeof snapshot.can_chat === "boolean") {
    uiState.can_chat = snapshot.can_chat;
  }
  if (typeof snapshot.chat_busy === "boolean") {
    uiState.chat_busy = snapshot.chat_busy;
  }

  if (
    uiState.state === "speaking" &&
    (prevState !== "speaking" || prevGesture !== uiState.gesture || prevSubtitle !== uiState.subtitle)
  ) {
    oneShotDoneForTurn = false;
  }

  if (JSON.stringify(uiState.health_logs) !== prevLogsKey) {
    uiState.page = 0;
  }

  renderStatusBar();
  renderHealthDrawer();
  selectAnimationForState(uiState.state);
  syncChestScreenImmediate();
  updateFraming(false);
}

function setPaused(paused) {
  uiState.windowPaused = Boolean(paused);
  if (isAnimationHalted()) {
    stopLoop();
  } else {
    updateFraming(false);
    startLoopIfAllowed();
  }
}

function callHost(methodName) {
  const api = window.pywebview && window.pywebview.api;
  if (api && typeof api[methodName] === "function") {
    api[methodName]();
  }
}

function resetRestingRing() {
  if (!floorRingMesh || !floorRingMat) {
    return;
  }
  const meta = STATE_META[uiState.state] || STATE_META.idle;
  floorRingMesh.scale.set(1, 1, 1);
  floorRingMat.color.setHex(meta.ringColor);
  floorRingMat.opacity = meta.ringOpacity;
}

btnMotion.addEventListener("click", () => {
  uiState.userMotionPaused = !uiState.userMotionPaused;
  updateMotionButton();
  if (isAnimationHalted()) {
    stopLoop();
    resetRestingRing();
    syncChestScreenImmediate();
    updateFraming(true);
  } else {
    startLoopIfAllowed();
  }
});

btnMinimize.addEventListener("click", () => {
  callHost("minimize");
});

btnQuit.addEventListener("click", () => {
  callHost("quit");
});

btnCloseDrawer.addEventListener("click", () => {
  uiState.health_panel_open = false;
  renderHealthDrawer();
  callHost("close_health_panel");
});

btnPrevPage.addEventListener("click", () => {
  if (uiState.page > 0) {
    uiState.page -= 1;
    renderHealthDrawer();
  }
});

btnNextPage.addEventListener("click", () => {
  const totalPages = Math.max(1, Math.ceil(uiState.health_logs.length / PAGE_SIZE));
  if (uiState.page < totalPages - 1) {
    uiState.page += 1;
    renderHealthDrawer();
  }
});

if (chatForm && chatInput) {
  chatForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    const text = chatInput.value.trim();
    if (!text || chatSubmitInFlight || uiState.chat_busy) {
      return;
    }
    const api = window.pywebview && window.pywebview.api;
    if (!api || typeof api.send_message !== "function") {
      return;
    }
    chatSubmitInFlight = true;
    renderChatForm();
    try {
      const res = await api.send_message(text);
      if (res && res.accepted) {
        chatInput.value = "";
      } else {
        subtitleText.textContent = "Baymax is finishing the current response. Please try again in a moment.";
      }
    } catch (_err) {
      // Host state loop reports errors cleanly through status bar.
    } finally {
      chatSubmitInFlight = false;
      renderChatForm();
    }
  });
}

window.addEventListener("keydown", (event) => {
  if (event.key !== "Escape") {
    return;
  }
  event.preventDefault();
  if (chatInput && document.activeElement === chatInput) {
    chatInput.blur();
  } else if (uiState.health_panel_open) {
    uiState.health_panel_open = false;
    renderHealthDrawer();
    callHost("close_health_panel");
  } else {
    callHost("minimize");
  }
});

window.addEventListener("resize", () => {
  updateFraming(true);
});

reducedMotionQuery.addEventListener("change", (event) => {
  uiState.userMotionPaused = event.matches;
  updateMotionButton();
  if (isAnimationHalted()) {
    stopLoop();
    resetRestingRing();
    syncChestScreenImmediate();
    updateFraming(true);
  } else {
    startLoopIfAllowed();
  }
});

function connectBridgeWebSocket(wsUrl) {
  if (!wsUrl || wsUrl === bridgeWsUrl || typeof WebSocket === "undefined") {
    return;
  }
  bridgeWsUrl = wsUrl;
  try {
    if (bridgeSocket) {
      bridgeSocket.close();
    }
    bridgeSocket = new WebSocket(wsUrl);
    bridgeSocket.addEventListener("message", (evt) => {
      try {
        const msg = JSON.parse(evt.data);
        if (!msg || typeof msg !== "object") return;
        const mergedScreen =
          msg.meta && typeof msg.meta === "object"
            ? { ...msg.meta, mode: msg.chest_screen || msg.meta.mode || "OFF" }
            : msg.chest_screen
            ? { mode: msg.chest_screen, pain_scale: msg.highlight ?? null }
            : null;
        applyState({
          ...uiState,
          state: msg.state || uiState.state,
          subtitle: typeof msg.subtitle === "string" ? msg.subtitle : uiState.subtitle,
          chest_screen: mergedScreen,
          highlight: typeof msg.highlight === "number" ? msg.highlight : null,
          speech_rms: typeof msg.speech_rms === "number" ? msg.speech_rms : uiState.speech_rms,
        });
      } catch (_err) {
        // Ignore malformed bridge frames cleanly.
      }
    });
  } catch (_err) {
    bridgeSocket = null;
  }
}

window.baymaxUI = {
  applyState,
  setPaused,
  connectBridge: connectBridgeWebSocket,
  hasChestScreen: () => Boolean(chestScreenMesh),
  getDebugState: () => ({
    sceneReady,
    state: uiState.state,
    activeClip: activeActionName,
    chestTexSize: CHEST_TEX_SIZE,
    chestMode: resolveEffectiveChestScreen().mode,
    chestOpacity,
    hasHeadBone: Boolean(headBone),
    hasEyeBones: Boolean(eyeBoneL && eyeBoneR),
    availableClips: Object.keys(actions),
  }),
};

const wsQuery = new URLSearchParams(window.location.search).get("ws");
if (wsQuery) {
  connectBridgeWebSocket(wsQuery);
}

window.addEventListener("pywebviewready", async () => {
  const api = window.pywebview && window.pywebview.api;
  if (api && typeof api.get_initial_state === "function") {
    try {
      const initial = await api.get_initial_state();
      applyState(initial);
      if (initial && typeof initial.visible === "boolean") {
        setPaused(!initial.visible);
      }
    } catch (_err) {
      // Ignore bridge startup race; host poll loop syncs within 50ms.
    }
  }
});

updateMotionButton();
renderStatusBar();
renderHealthDrawer();
initThreeStudio();
