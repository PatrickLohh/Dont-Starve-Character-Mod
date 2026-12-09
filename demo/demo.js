"use strict";

const $ = (id) => document.getElementById(id);
const state = {
  server: null,
  project: null,
  direction: "front",
  seeds: null,
  ratio: 0.63,
  image: null,
  contentBox: null,
  metrics: null,
  drag: null,
  plan: null,
};
const directionNames = { front: "正面", side: "侧面", back: "背面" };
const geometryMessages = {
  pass: "自动检查通过，仍需目视复核",
  review: "部分尺寸或动作需要人工复核",
  fail: "发现拆件或关节问题，需要修正",
};
let toastTimer = null;

function toast(message, error = false) {
  clearTimeout(toastTimer);
  $("toast").textContent = message;
  $("toast").classList.toggle("error", error);
  $("toast").hidden = false;
  toastTimer = setTimeout(() => { $("toast").hidden = true; }, error ? 8000 : 4500);
}

function busy(message) {
  $("busy-text").textContent = message;
  $("busy").hidden = false;
}

function idle() {
  $("busy").hidden = true;
}

async function api(path, options = {}) {
  const response = await fetch(path, {
    ...options,
    headers: options.body ? { "Content-Type": "application/json" } : undefined,
  });
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "操作未完成");
  return data.result ?? data;
}

async function run(message, action) {
  busy(message);
  try {
    return await action();
  } catch (error) {
    console.error(error);
    toast(error.message, true);
    return null;
  } finally {
    idle();
  }
}

function clone(value) {
  return JSON.parse(JSON.stringify(value));
}

function currentView() {
  return state.project?.views[state.direction] || null;
}

function fileAsDataUrl(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve({ filename: file.name, data: reader.result });
    reader.onerror = () => reject(new Error(`无法读取 ${file.name}`));
    reader.readAsDataURL(file);
  });
}

function updatePlan() {
  const plan = state.plan;
  if (!plan) return;
  $("plan").hidden = false;
  $("plan-template").textContent = `${plan.template} · 安全模式`;
  $("plan-gameplay").textContent = `${plan.gameplay.label}：生命 ${plan.gameplay.health} / 饥饿 ${plan.gameplay.hunger} / 理智 ${plan.gameplay.sanity}`;
  $("plan-rules").replaceChildren(...plan.rules.map((rule) => {
    const chip = document.createElement("span");
    chip.textContent = rule;
    return chip;
  }));
  $("plan-steps").replaceChildren(...plan.steps.map((step) => {
    const item = document.createElement("li");
    item.textContent = step;
    return item;
  }));
  $("create-project").disabled = false;
}

function renderProject() {
  const project = state.project;
  if (!project) {
    $("project-banner").hidden = true;
    $("master-empty").hidden = false;
    $("master-status").textContent = "尚未选择角色项目";
    $("animation-preview").hidden = true;
    $("preview-empty").hidden = false;
    $("download-mod").hidden = true;
    $("review-link").hidden = true;
    $("geometry-status").hidden = true;
    ["generate-masters", "check-generation", "approve-masters", "save-keypoints", "reset-keypoints", "build-preview", "export-mod"]
      .forEach((id) => { $(id).disabled = true; });
    $("analyze-keypoints").hidden = true;
    drawCanvas();
    return;
  }
  $("project-banner").hidden = false;
  $("current-name").textContent = project.display_name;
  $("project-mode").textContent = project.editable ? "我的项目" : "只读示例";
  $("current-concept").textContent = project.concept;
  const view = currentView();
  const editable = project.editable;
  $("master-upload").parentElement.hidden = !editable;
  $("check-generation").disabled = !editable;
  $("generate-masters").disabled = !editable;
  $("generate-masters").textContent = Object.values(project.views).some((item) => item.url) ? "重新生成三向形象" : "云端生成三向形象";
  $("approve-masters").disabled = !editable || !Object.values(project.views).every((item) => item.url) || project.approved;
  $("approve-masters").textContent = project.approved ? "三向母版已验收" : "我已完成三向目视验收";
  $("save-keypoints").disabled = !editable || !view?.url;
  $("reset-keypoints").disabled = !view?.url;
  $("analyze-keypoints").hidden = !editable || !project.vision_available || !view?.url;
  $("build-preview").disabled = !editable || !project.approved;
  $("export-mod").disabled = !editable || !project.review.geometry_status || project.review.geometry_status === "fail";
  $("keypoint-note").textContent = editable
    ? `当前使用${project.keypoint_source === "cloud" ? "云端分析" : project.keypoint_source === "manual" ? "人工校正" : "安全模板"}；每个方向可以分别保存。`
    : "示例中可拖动体验，修改不会保存。创建自己的项目后可保存并用于拆件。";
  if (view?.url) {
    $("master-status").textContent = `${directionNames[state.direction]}母版已就绪 · ${view.size[0]}×${view.size[1]} · ${view.seed_source === "saved" ? "已保存定位" : "模板定位"}`;
    $("master-empty").hidden = true;
  } else {
    $("master-status").textContent = `还缺少${directionNames[state.direction]}母版`;
    $("master-empty").textContent = `请生成或上传${directionNames[state.direction]}完整角色形象`;
    $("master-empty").hidden = false;
  }
  if (project.review.geometry_status) {
    const status = project.review.geometry_status;
    $("geometry-status").hidden = false;
    $("geometry-status").className = `pill ${status}`;
    $("geometry-status").textContent = geometryMessages[status] || status;
  } else $("geometry-status").hidden = true;
  if (project.review.animation) {
    $("review-link").hidden = false;
    $("review-link").href = `${project.review.animation}?v=${Date.now()}`;
  } else $("review-link").hidden = true;
  if (project.review.animation || !editable) {
    const source = `/view/?character=${encodeURIComponent(project.name)}`;
    if ($("animation-preview").getAttribute("src") !== source) $("animation-preview").src = source;
    $("animation-preview").hidden = false;
    $("preview-empty").hidden = true;
  } else {
    $("animation-preview").hidden = true;
    $("preview-empty").hidden = false;
  }
  if (project.download_url) {
    $("download-mod").hidden = false;
    $("download-mod").href = project.download_url;
  } else $("download-mod").hidden = true;
}

async function loadProject(name) {
  const project = await api(`/api/project?name=${encodeURIComponent(name)}`);
  state.project = project;
  state.ratio = project.head_crop_ratio;
  state.seeds = clone(currentView().seeds);
  $("neck-ratio").value = Math.round(state.ratio * 100);
  $("neck-value").textContent = `${Math.round(state.ratio * 100)}%`;
  renderProject();
  loadMasterImage();
}

function computeContentBox(image) {
  const offscreen = document.createElement("canvas");
  offscreen.width = image.naturalWidth;
  offscreen.height = image.naturalHeight;
  const context = offscreen.getContext("2d", { willReadFrequently: true });
  context.drawImage(image, 0, 0);
  const pixels = context.getImageData(0, 0, offscreen.width, offscreen.height).data;
  let left = offscreen.width, top = offscreen.height, right = -1, bottom = -1;
  const step = Math.max(1, Math.floor(Math.max(offscreen.width, offscreen.height) / 1200));
  for (let y = 0; y < offscreen.height; y += step) {
    for (let x = 0; x < offscreen.width; x += step) {
      const index = (y * offscreen.width + x) * 4;
      const alpha = pixels[index + 3];
      const difference = Math.max(
        Math.abs(pixels[index] - 255),
        Math.abs(pixels[index + 1] - 255),
        Math.abs(pixels[index + 2] - 255),
      );
      if (alpha > 0 && difference > 18) {
        left = Math.min(left, x);
        top = Math.min(top, y);
        right = Math.max(right, x);
        bottom = Math.max(bottom, y);
      }
    }
  }
  if (right < 0) return { x: 0, y: 0, width: image.naturalWidth, height: image.naturalHeight };
  return { x: left, y: top, width: right - left + 1, height: bottom - top + 1 };
}

function loadMasterImage() {
  state.image = null;
  state.contentBox = null;
  state.drag = null;
  const view = currentView();
  if (view) {
    state.seeds = clone(view.seeds);
    state.ratio = state.project.head_crop_ratio;
  }
  drawCanvas();
  if (!view?.url) return;
  const image = new Image();
  image.onload = () => {
    if (currentView()?.url !== view.url) return;
    state.image = image;
    state.contentBox = computeContentBox(image);
    drawCanvas();
  };
  image.onerror = () => toast("母版图片载入失败", true);
  image.src = `${view.url}?v=${Date.now()}`;
}

function resizeCanvas() {
  const canvas = $("master-canvas");
  const rect = canvas.getBoundingClientRect();
  const dpr = window.devicePixelRatio || 1;
  canvas.width = Math.max(1, Math.round(rect.width * dpr));
  canvas.height = Math.max(1, Math.round(rect.height * dpr));
  drawCanvas();
}

function drawCanvas() {
  const canvas = $("master-canvas");
  const context = canvas.getContext("2d");
  const dpr = window.devicePixelRatio || 1;
  const width = canvas.width / dpr;
  const height = canvas.height / dpr;
  context.setTransform(dpr, 0, 0, dpr, 0, 0);
  context.clearRect(0, 0, width, height);
  if (!state.image) {
    state.metrics = null;
    return;
  }
  const image = state.image;
  const margin = 18;
  const scale = Math.min((width - margin * 2) / image.naturalWidth, (height - margin * 2) / image.naturalHeight);
  const drawWidth = image.naturalWidth * scale;
  const drawHeight = image.naturalHeight * scale;
  const offsetX = (width - drawWidth) / 2;
  const offsetY = (height - drawHeight) / 2;
  state.metrics = { scale, offsetX, offsetY, drawWidth, drawHeight };
  context.fillStyle = "#fff";
  context.fillRect(offsetX, offsetY, drawWidth, drawHeight);
  context.drawImage(image, offsetX, offsetY, drawWidth, drawHeight);
  if (!$("show-keypoints").checked || !state.seeds) return;
  if (state.contentBox) {
    const box = state.contentBox;
    const neckY = offsetY + (box.y + box.height * state.ratio) * scale;
    context.save();
    context.strokeStyle = "#9b643c";
    context.lineWidth = 2;
    context.setLineDash([8, 5]);
    context.beginPath();
    context.moveTo(offsetX + 6, neckY);
    context.lineTo(offsetX + drawWidth - 6, neckY);
    context.stroke();
    context.setLineDash([]);
    context.fillStyle = "#9b643c";
    context.font = "12px system-ui";
    context.fillText("颈线", offsetX + 10, neckY - 7);
    context.restore();
  }
  const labels = state.project?.template.symbol_labels || {};
  Object.entries(state.seeds).forEach(([key, point]) => {
    if (!point) return;
    const symbol = key.split("/")[0];
    const x = offsetX + point[0] * drawWidth;
    const y = offsetY + point[1] * drawHeight;
    const body = symbol === "torso" || symbol === "torso_pelvis";
    context.beginPath();
    context.arc(x, y, state.drag?.key === key ? 10 : 8, 0, Math.PI * 2);
    context.fillStyle = body ? "#477b75" : "#b55d48";
    context.fill();
    context.lineWidth = 2;
    context.strokeStyle = "#fff";
    context.stroke();
    context.font = "11px system-ui";
    context.fillStyle = "#302d2a";
    const slot = key.includes("#") ? Number(key.split("#")[1]) + 1 : "";
    context.fillText(`${labels[symbol] || symbol}${slot}`, x + 11, y - 10);
  });
}

function pointerPosition(event) {
  const rect = $("master-canvas").getBoundingClientRect();
  return { x: event.clientX - rect.left, y: event.clientY - rect.top };
}

$("master-canvas").addEventListener("pointerdown", (event) => {
  if (!state.image || !state.metrics || !state.seeds || !$("show-keypoints").checked) return;
  const position = pointerPosition(event);
  const { scale, offsetX, offsetY } = state.metrics;
  let closest = null;
  for (const [key, point] of Object.entries(state.seeds)) {
    if (!point) continue;
    const x = offsetX + point[0] * state.image.naturalWidth * scale;
    const y = offsetY + point[1] * state.image.naturalHeight * scale;
    const distance = Math.hypot(position.x - x, position.y - y);
    if (distance <= 18 && (!closest || distance < closest.distance)) closest = { key, distance };
  }
  if (!closest) return;
  state.drag = closest;
  $("master-canvas").setPointerCapture(event.pointerId);
  drawCanvas();
});

$("master-canvas").addEventListener("pointermove", (event) => {
  if (!state.drag || !state.metrics) return;
  const position = pointerPosition(event);
  const { scale, offsetX, offsetY } = state.metrics;
  const x = Math.max(0, Math.min(1, (position.x - offsetX) / (state.image.naturalWidth * scale)));
  const y = Math.max(0, Math.min(1, (position.y - offsetY) / (state.image.naturalHeight * scale)));
  state.seeds[state.drag.key] = [x, y];
  drawCanvas();
});

function endDrag() {
  state.drag = null;
  drawCanvas();
}
$("master-canvas").addEventListener("pointerup", endDrag);
$("master-canvas").addEventListener("pointercancel", endDrag);

$("make-plan").addEventListener("click", () => run("正在整理安全方案…", async () => {
  state.plan = await api("/api/plan", {
    method: "POST",
    body: JSON.stringify({ concept: $("concept").value, gameplay: $("gameplay").value }),
  });
  updatePlan();
}));

$("create-project").addEventListener("click", () => run("正在创建独立角色项目…", async () => {
  const files = [...$("references").files];
  if (files.length > 3) throw new Error("最多选择三张身份参考图");
  const references = await Promise.all(files.map(fileAsDataUrl));
  const project = await api("/api/create", {
    method: "POST",
    body: JSON.stringify({
      name: $("character-name").value.trim(),
      display_name: $("display-name").value.trim(),
      concept: $("concept").value,
      gameplay: $("gameplay").value,
      references,
    }),
  });
  await loadProject(project.name);
  toast(`已创建 ${project.display_name}，接下来准备三向完整形象`);
  $("master-section").scrollIntoView();
}));

$("open-sample").addEventListener("click", () => run("正在打开示例…", async () => {
  if (!state.server.sample) throw new Error("本地示例不存在");
  await loadProject(state.server.sample);
  $("master-section").scrollIntoView();
}));

$("new-project").addEventListener("click", () => {
  state.project = null;
  state.image = null;
  state.seeds = null;
  renderProject();
  $("character-section").scrollIntoView();
  $("display-name").focus();
});

document.querySelectorAll("[data-direction]").forEach((button) => {
  button.addEventListener("click", () => {
    state.direction = button.dataset.direction;
    document.querySelectorAll("[data-direction]").forEach((item) => item.classList.toggle("active", item === button));
    if (state.project) {
      state.ratio = state.project.head_crop_ratio;
      state.seeds = clone(currentView().seeds);
      $("neck-ratio").value = Math.round(state.ratio * 100);
      $("neck-value").textContent = `${Math.round(state.ratio * 100)}%`;
    }
    renderProject();
    loadMasterImage();
  });
});

document.querySelectorAll("[data-target]").forEach((button) => {
  button.addEventListener("click", () => $(button.dataset.target).scrollIntoView());
});

$("check-generation").addEventListener("click", () => run("正在检查参考图与生成条件…", async () => {
  await api("/api/generate", {
    method: "POST",
    body: JSON.stringify({ name: state.project.name, dry_run: true }),
  });
  toast("生成条件检查完成，本次未调用云端生图");
}));

$("generate-masters").addEventListener("click", () => run("正在云端绘制三向完整形象，请稍候…", async () => {
  const force = Object.values(state.project.views).some((view) => view.url);
  if (!window.confirm("将调用混元云端服务生成三张母版，会产生 API 费用。生成结果默认为待验收，不会直接进入导出。是否继续？")) return;
  const project = await api("/api/generate", {
    method: "POST",
    body: JSON.stringify({ name: state.project.name, confirmed: true, force }),
  });
  await loadProject(project.name);
  toast("三向母版已生成，请逐张目视检查，再保存拆件定位");
}));

$("master-upload").addEventListener("change", async (event) => {
  const file = event.target.files[0];
  event.target.value = "";
  if (!file) return;
  await run("正在上传母版…", async () => {
    const upload = await fileAsDataUrl(file);
    const project = await api("/api/import", {
      method: "POST",
      body: JSON.stringify({ name: state.project.name, direction: state.direction, upload }),
    });
    await loadProject(project.name);
    toast(`${directionNames[state.direction]}母版已保存，请检查图片并校正关键点`);
  });
});

$("analyze-keypoints").addEventListener("click", () => run("正在请云端模型识别部件位置…", async () => {
  const project = await api("/api/analyze", {
    method: "POST",
    body: JSON.stringify({ name: state.project.name, direction: state.direction }),
  });
  await loadProject(project.name);
  toast("云端定位已保存，请拖动复核关键点");
}));

$("save-keypoints").addEventListener("click", () => run("正在保存拆件定位…", async () => {
  const project = await api("/api/keypoints", {
    method: "POST",
    body: JSON.stringify({
      name: state.project.name,
      direction: state.direction,
      seeds: state.seeds,
      head_crop_ratio: state.ratio,
    }),
  });
  await loadProject(project.name);
  toast(`${directionNames[state.direction]}关键点已保存`);
}));

$("reset-keypoints").addEventListener("click", () => {
  state.seeds = clone(state.project.template.seeds[state.direction]);
  state.ratio = state.project.template.master_head_crop_ratio;
  $("neck-ratio").value = Math.round(state.ratio * 100);
  $("neck-value").textContent = `${Math.round(state.ratio * 100)}%`;
  drawCanvas();
  toast("已恢复当前方向的模板点，保存后生效");
});

$("show-keypoints").addEventListener("change", drawCanvas);
$("neck-ratio").addEventListener("input", (event) => {
  state.ratio = Number(event.target.value) / 100;
  $("neck-value").textContent = `${event.target.value}%`;
  drawCanvas();
});

$("approve-masters").addEventListener("click", () => run("正在记录母版验收…", async () => {
  const project = await api("/api/approve", {
    method: "POST",
    body: JSON.stringify({ name: state.project.name }),
  });
  await loadProject(project.name);
  toast("母版验收已记录，可以生成动作预览");
  $("preview-section").scrollIntoView();
}));

$("build-preview").addEventListener("click", () => run("正在拆件、装配并检查动作，可能需要几分钟…", async () => {
  const project = await api("/api/build", {
    method: "POST",
    body: JSON.stringify({ name: state.project.name }),
  });
  await loadProject(project.name);
  const status = project.review.geometry_status;
  toast(geometryMessages[status] || "动作预览已生成", status === "fail");
}));

$("export-mod").addEventListener("click", () => run("正在导出角色 Mod…", async () => {
  const result = await api("/api/export", {
    method: "POST",
    body: JSON.stringify({ name: state.project.name }),
  });
  await loadProject(result.project.name);
  toast("Mod 已导出，可以下载压缩包");
}));

new ResizeObserver(resizeCanvas).observe($("master-canvas"));

async function init() {
  state.server = await api("/api/state");
  $("open-sample").disabled = !state.server.sample;
  if (state.server.sample) await loadProject(state.server.sample);
  else renderProject();
}

init().catch((error) => {
  console.error(error);
  toast(error.message, true);
  renderProject();
});
