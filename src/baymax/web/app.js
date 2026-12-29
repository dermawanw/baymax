import * as THREE from "./vendor/three.module.min.js";
import { GLTFLoader } from "./vendor/GLTFLoader.js";
import { RoomEnvironment } from "./vendor/RoomEnvironment.js";

const PAGE_SIZE = 4;

const STATE_META = {
  idle: { label: "Standby", clip: "Idle", ringColor: 0x9aa6b4, ringOpacity: 0.18 },
  listening: { label: "Listening", clip: "Listening", ringColor: 0x0f766e, ringOpacity: 0.42 },
  looking: { label: "Looking", clip: "Looking", ringColor: 0xb45309, ringOpacity: 0.48 },
  thinking: { label: "Thinking", clip: "Thinking", ringColor: 0x4a5568, ringOpacity: 0.28 },
  speaking: { label: "Speaking", clip: "Speaking", ringColor: 0x0f766e, ringOpacity: 0.42 },
  error: { label: "Check device", clip: "Error", ringColor: 0xd9383a, ringOpacity: 0.48 },
};

const appShell = document.getElementById("app-shell");
const canvas = document.getElementById("baymax-canvas");
const sceneLoading = document.getElementById("scene-loading");
const sceneFallback = document.getElementById("scene-fallback");
const sceneFallbackReason = document.getElementById("scene-fallback-reason");
const statusBar = document.getElementById("status-bar");
const stateLabel = document.getElementById("state-label");
const subtitleText = document.getElementById("subtitle-text");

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
  page: 0,
  windowPaused: false,
  userMotionPaused: reducedMotionQuery.matches,
};

let renderer = null;
let scene = null;
let camera = null;
let mixer = null;
let actions = {};
let activeAction = null;
let floorRingMat = null;
let floorRingMesh = null;
let baymaxCenterY = 0.96;
let baseCameraZ = 4.1;
let currentLookX = 0.0;
let targetLookX = 0.0;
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
  if (!renderer || !scene || !camera) {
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

function updateFraming(snap = false) {
  if (!camera || !renderer) {
    return;
  }
  const width = Math.max(1, window.innerWidth);
  const height = Math.max(1, window.innerHeight);
  const aspect = width / height;
  camera.aspect = aspect;

  // Frame full-body Baymax comfortably across 16:9, 16:10, ultrawide, and narrow resizes
  const fovRad = THREE.MathUtils.degToRad(camera.fov);
  const fitHeightZ = 1.38 / Math.tan(fovRad / 2);
  const fitWidthZ = 1.05 / (Math.tan(fovRad / 2) * Math.max(0.65, aspect));
  baseCameraZ = Math.max(3.45, fitHeightZ, fitWidthZ);

  // Shift look target slightly right (moves Baymax cleanly left) when right-side drawer is open
  const drawerActiveDesktop = uiState.health_panel_open && width > 900;
  targetLookX = drawerActiveDesktop ? 0.56 : 0.0;

  if (snap || isAnimationHalted()) {
    currentLookX = targetLookX;
  }
  camera.position.set(currentLookX * 0.35, baymaxCenterY + 0.14, baseCameraZ);
  camera.lookAt(currentLookX, baymaxCenterY - 0.03, 0);
  camera.updateProjectionMatrix();

  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  renderer.setSize(width, height, false);
  renderSingleFrame();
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
  const nextAction = actions[meta.clip] || actions.Idle;
  if (!nextAction) {
    return;
  }
  if (activeAction === nextAction) {
    return;
  }
  nextAction.reset();
  nextAction.setEffectiveTimeScale(1);
  nextAction.setEffectiveWeight(1);
  nextAction.play();
  if (activeAction) {
    activeAction.crossFadeTo(nextAction, isAnimationHalted() ? 0.01 : 0.35, false);
  }
  activeAction = nextAction;
  if (isAnimationHalted()) {
    mixer.update(0.02);
    renderSingleFrame();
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

  // Smooth camera shift when Health History drawer opens or closes
  if (Math.abs(targetLookX - currentLookX) > 0.001) {
    currentLookX += (targetLookX - currentLookX) * Math.min(1, dt * 6.5);
    camera.position.x = currentLookX * 0.35;
    camera.lookAt(currentLookX, baymaxCenterY - 0.03, 0);
  }

  // Subtle state-reactive studio floor ring motion (MOTION 2)
  if (floorRingMesh && floorRingMat) {
    const meta = STATE_META[uiState.state] || STATE_META.idle;
    if (uiState.state === "listening" || uiState.state === "speaking") {
      const pulse = 1.0 + 0.06 * Math.sin(elapsedSec * 3.4);
      floorRingMesh.scale.set(pulse, pulse, 1);
      floorRingMat.opacity = meta.ringOpacity * (0.78 + 0.22 * Math.sin(elapsedSec * 3.4));
    } else if (uiState.state === "looking") {
      floorRingMesh.rotation.z = elapsedSec * 1.4;
      const pulse = 1.0 + 0.04 * Math.sin(elapsedSec * 4.5);
      floorRingMesh.scale.set(pulse, pulse, 1);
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

function initThreeStudio() {
  try {
    renderer = new THREE.WebGLRenderer({
      canvas,
      antialias: true,
      alpha: false,
      powerPreference: "low-power",
    });
  } catch (err) {
    showFallback("WebGL could not start on this display. Voice controls and health history remain active.");
    return;
  }

  renderer.outputColorSpace = THREE.SRGBColorSpace;
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.04;

  scene = new THREE.Scene();
  scene.background = new THREE.Color(0xeef1f6);
  scene.fog = new THREE.Fog(0xeef1f6, 9.0, 22.0);

  camera = new THREE.PerspectiveCamera(34, window.innerWidth / Math.max(1, window.innerHeight), 0.1, 40);

  // Procedural soft clinical studio reflections via RoomEnvironment (zero external HDRI)
  const pmrem = new THREE.PMREMGenerator(renderer);
  const envTexture = pmrem.fromScene(new RoomEnvironment(), 0.04).texture;
  scene.environment = envTexture;
  if ("environmentIntensity" in scene) {
    scene.environmentIntensity = 0.55;
  }
  pmrem.dispose();

  // Soft 3-point clinical vinyl studio lights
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

  // Subtle soft studio floor disc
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

  // Soft radial contact shadow under Baymax's feet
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

  // State-reactive studio ring around Baymax's feet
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

  const loader = new GLTFLoader();
  loader.load(
    "./assets/baymax.glb",
    (gltf) => {
      const model = gltf.scene;
      scene.add(model);

      // Compute grounded bounding box to frame Baymax reliably
      const box = new THREE.Box3().setFromObject(model);
      const center = new THREE.Vector3();
      box.getCenter(center);
      model.position.x -= center.x;
      model.position.z -= center.z;
      model.position.y -= box.min.y;
      baymaxCenterY = Math.max(0.5, (box.max.y - box.min.y) * 0.5);

      mixer = new THREE.AnimationMixer(model);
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

function renderStatusBar() {
  const key = STATE_META[uiState.state] ? uiState.state : "idle";
  const meta = STATE_META[key];
  statusBar.dataset.state = key;
  stateLabel.textContent = meta.label;
  subtitleText.textContent =
    uiState.subtitle && uiState.subtitle.trim()
      ? uiState.subtitle
      : key === "idle"
      ? 'Say "Hey Baymax" whenever you need assistance.'
      : meta.label;
}

function applyState(snapshot) {
  if (!snapshot || typeof snapshot !== "object") {
    return;
  }
  const prevLogsKey = JSON.stringify(uiState.health_logs);
  uiState.state = snapshot.state || "idle";
  uiState.subtitle = snapshot.subtitle || "";
  uiState.visible = Boolean(snapshot.visible);
  uiState.health_panel_open = Boolean(snapshot.health_panel_open);
  uiState.health_logs_loading = Boolean(snapshot.health_logs_loading);
  uiState.health_logs = Array.isArray(snapshot.health_logs) ? snapshot.health_logs : [];
  uiState.health_logs_error = snapshot.health_logs_error || null;

  if (JSON.stringify(uiState.health_logs) !== prevLogsKey) {
    uiState.page = 0;
  }

  renderStatusBar();
  renderHealthDrawer();
  selectAnimationForState(uiState.state);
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

btnMotion.addEventListener("click", () => {
  uiState.userMotionPaused = !uiState.userMotionPaused;
  updateMotionButton();
  if (isAnimationHalted()) {
    stopLoop();
    renderSingleFrame();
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

window.addEventListener("keydown", (event) => {
  if (event.key !== "Escape") {
    return;
  }
  event.preventDefault();
  if (uiState.health_panel_open) {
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
    renderSingleFrame();
  } else {
    startLoopIfAllowed();
  }
});

window.baymaxUI = {
  applyState,
  setPaused,
};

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
