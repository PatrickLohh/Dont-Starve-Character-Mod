"use strict";

const $ = (id) => document.getElementById(id);
const canvas = $("stage");
const ctx = canvas.getContext("2d");
const state = {
  manifest: null,
  build: null,
  stategraph: null,
  statesByName: new Map(),
  globalTransitions: [],
  bank: null,
  groups: new Map(),
  animationMeta: [],
  currentGroup: null,
  animation: null,
  frame: 0,
  playing: true,
  speed: 1,
  equipment: "unarmed",
  scale: 1,
  cx: 0,
  cy: 0,
  dirty: true,
  renderId: 0,
  selectedPart: null,
  images: new Map(),
  width: 0,
  height: 0,
  dpr: 1,
};

const PHASE_LABELS = { pre: "准备", main: "主段", loop: "循环", lag: "收势", pst: "收尾", other: "其他" };
const FACING_LABELS = { down: "正面", up: "背面", facing5: "侧面", facing248: "斜向", "": "无朝向" };
const PHASE_ORDER = ["pre", "main", "loop", "lag", "pst", "other"];

async function fetchJson(path) {
  const response = await fetch(path);
  if (!response.ok) throw new Error(`${response.status} ${response.statusText}: ${path}`);
  return response.json();
}

function symbolFrame(symbolName, frameNumber) {
  const symbol = state.build.symbols[symbolName];
  if (!symbol || !symbol.frames.length) return null;
  let selected = symbol.frames[0];
  for (const frame of symbol.frames) {
    if (frame.frame > frameNumber) break;
    selected = frame;
  }
  return selected;
}

function equipmentDefinition() {
  return state.manifest.equipment?.find((entry) => entry.id === state.equipment) || null;
}

function resolvedSymbol(element) {
  const equipment = equipmentDefinition();
  if (equipment && element.symbol === equipment.target_symbol) return equipment.source_symbol;
  return element.symbol;
}

function isElementVisible(element) {
  if ($("show-alternates").checked) return true;
  if (element.layer === "HEAD_HAT") return false;
  if (state.equipment === "unarmed" && element.layer === "ARM_carry") return false;
  if (state.equipment !== "unarmed" && element.layer === "ARM_normal") return false;
  return true;
}

function setEquipment(value) {
  state.equipment = value;
  $("equipment").value = value;
  state.dirty = true;
  if (state.animation) updateFrameDetails();
}

function autoEquipment(family) {
  if (["atk", "spearjab", "toolpunch"].includes(family) && state.equipment === "unarmed" &&
      state.manifest.equipment?.some((entry) => entry.id === "spear")) {
    setEquipment("spear");
  }
}

function loadSprite(frame) {
  if (!frame) return Promise.resolve(null);
  if (!state.images.has(frame.image)) {
    const promise = new Promise((resolve) => {
      const image = new Image();
      image.onload = () => resolve(image);
      image.onerror = () => {
        console.error(`无法载入 ${frame.image}`);
        resolve(null);
      };
      image.src = `/data/${frame.image}`;
    });
    state.images.set(frame.image, promise);
  }
  return state.images.get(frame.image);
}

function resizeCanvas() {
  const rect = canvas.getBoundingClientRect();
  const wasEmpty = !state.width || !state.height;
  const dpr = window.devicePixelRatio || 1;
  state.width = rect.width;
  state.height = rect.height;
  state.dpr = dpr;
  canvas.width = Math.max(1, Math.round(rect.width * dpr));
  canvas.height = Math.max(1, Math.round(rect.height * dpr));
  if (wasEmpty && state.animation && rect.width && rect.height) fitView();
  state.dirty = true;
}

function viewTransform() {
  return {
    x: state.width / 2 - state.cx * state.scale,
    y: state.height / 2 - state.cy * state.scale,
  };
}

function drawBackground() {
  ctx.setTransform(state.dpr, 0, 0, state.dpr, 0, 0);
  ctx.fillStyle = "#202326";
  ctx.fillRect(0, 0, state.width, state.height);
  if (!$("show-grid").checked) return;
  const origin = viewTransform();
  const step = Math.max(12, 50 * state.scale);
  const ox = ((origin.x % step) + step) % step;
  const oy = ((origin.y % step) + step) % step;
  ctx.strokeStyle = "#2d3135";
  ctx.lineWidth = 1;
  ctx.beginPath();
  for (let x = ox; x < state.width; x += step) { ctx.moveTo(x, 0); ctx.lineTo(x, state.height); }
  for (let y = oy; y < state.height; y += step) { ctx.moveTo(0, y); ctx.lineTo(state.width, y); }
  ctx.stroke();
  ctx.strokeStyle = "#625439";
  ctx.beginPath();
  ctx.moveTo(origin.x - 12, origin.y); ctx.lineTo(origin.x + 12, origin.y);
  ctx.moveTo(origin.x, origin.y - 12); ctx.lineTo(origin.x, origin.y + 12);
  ctx.stroke();
  ctx.fillStyle = "#9c875b";
  ctx.fillText("(0, 0)", origin.x + 8, origin.y - 8);
}

async function render() {
  const renderId = ++state.renderId;
  drawBackground();
  if (!state.animation) return;
  const frame = state.animation.frames[Math.floor(state.frame)];
  if (!frame) return;
  const isolate = $("isolate-part").checked;
  const elements = frame.elements.filter((element) => {
    if (!isElementVisible(element)) return false;
    return !isolate || partKey(element) === state.selectedPart;
  });
  const resolved = elements.map((element) => {
    const symbol = resolvedSymbol(element);
    return { element, symbol, buildFrame: symbolFrame(symbol, element.frame) };
  }).reverse();
  const images = await Promise.all(resolved.map((item) => loadSprite(item.buildFrame)));
  if (renderId !== state.renderId) return;
  const origin = viewTransform();
  const scale = state.scale * state.dpr;
  const offsetX = origin.x * state.dpr;
  const offsetY = origin.y * state.dpr;
  let missing = 0;
  resolved.forEach(({ element, buildFrame }, index) => {
    const image = images[index];
    if (!image || !buildFrame) { missing++; return; }
    const [a, b, c, d, tx, ty] = element.matrix;
    ctx.setTransform(scale * a, scale * b, scale * c, scale * d,
      offsetX + scale * tx, offsetY + scale * ty);
    const [x, y, w, h] = buildFrame.bbox;
    ctx.drawImage(image, x - w / 2, y - h / 2, w, h);
  });
  ctx.setTransform(state.dpr, 0, 0, state.dpr, 0, 0);
  if ($("show-labels").checked) {
    ctx.font = "11px system-ui";
    resolved.forEach(({ element, symbol }) => {
      ctx.fillStyle = "#f5c86a";
      ctx.fillText(symbol, origin.x + element.matrix[4] * state.scale + 4,
        origin.y + element.matrix[5] * state.scale - 4);
    });
  }
  if (missing) {
    ctx.fillStyle = "#a9a293";
    ctx.fillText(`${missing} 个可选或外部覆盖符号未载入`, 12, state.height - 12);
  }
}

function partKey(element) {
  return `${element.symbol}:${element.order}`;
}

function selectPart(element) {
  setPlaying(false);
  state.selectedPart = partKey(element);
  const symbol = resolvedSymbol(element);
  const frame = symbolFrame(symbol, element.frame);
  $("part-image").hidden = !frame;
  $("part-image").src = frame ? `/data/${frame.image}` : "";
  $("part-json").textContent = JSON.stringify({
    symbol: element.symbol,
    resolved_symbol: symbol,
    animation_frame: element.frame,
    resolved_build_frame: frame ? frame.frame : null,
    layer: element.layer,
    z: element.z,
    matrix: element.matrix,
    bbox: frame ? frame.bbox : null,
    image: frame ? frame.image : null,
  }, null, 2);
  document.querySelectorAll("#parts-list button").forEach((button) => {
    button.classList.toggle("active", button.dataset.key === state.selectedPart);
  });
  state.dirty = true;
}

function stateForMeta(meta) {
  if (!meta || !state.stategraph) return null;
  const aliases = { atk: "attack", punch: "attack", toolpunch: "attack", spearjab: "attack" };
  const preferredName = aliases[meta.family] || meta.family;
  let best = null;
  let bestScore = -1;
  for (const graphState of state.stategraph.states) {
    const matches = graphState.animations.some((call) => {
      const resolved = call.literal || (call.variable ? meta.family + call.suffix : null);
      return resolved === meta.localName;
    });
    if (!matches) continue;
    let score = 0;
    if (graphState.name === preferredName) score += 1000;
    if (graphState.name === meta.family) score += 1000;
    if (graphState.name.startsWith(`${meta.family}_`)) score += 100;
    if (score > bestScore) {
      best = graphState;
      bestScore = score;
    }
  }
  return best;
}

function updateStateDetails(frame) {
  let graphState = null;
  if (frame?._state) graphState = state.statesByName.get(frame._state) || null;
  if (!graphState && state.currentGroup && !state.animation.isSequence) {
    graphState = stateForMeta(state.animationMeta[state.animation._index]);
  }
  $("current-state").textContent = graphState ? graphState.name : "未映射";
  if (state.animation.isSequence) {
    $("state-path").textContent = `${state.animation.statePath.join(" → ")}${state.animation.sequenceSource === "files" ? "（文件阶段回退）" : ""}`;
  } else {
    $("state-path").textContent = "单段播放";
  }
  if (!graphState) {
    $("state-transitions").textContent = "—";
    return;
  }
  const transitions = [];
  const seen = new Set();
  for (const transition of graphState.transitions) {
    const label = `${transition.trigger} → ${transition.target}`;
    if (!seen.has(label)) {
      seen.add(label);
      transitions.push(label);
    }
  }
  $("state-transitions").textContent = transitions.length ? transitions.slice(0, 5).join("\n") : "无";
  $("state-transitions").title = transitions.join("\n");
}

function updatePartButton(button, element) {
  const key = partKey(element);
  button.dataset.key = key;
  button.classList.toggle("active", key === state.selectedPart);
  const name = document.createElement("span");
  const symbol = resolvedSymbol(element);
  name.textContent = symbol === element.symbol ? `${symbol} [${element.frame}]` : `${element.symbol} → ${symbol} [${element.frame}]`;
  const z = document.createElement("span");
  z.className = "z";
  z.textContent = element.z.toFixed(2);
  button.replaceChildren(name, z);
  button.onclick = () => selectPart(element);
}

function updateFrameDetails() {
  const animation = state.animation;
  if (!animation) return;
  state.frame = Math.max(0, Math.min(animation.frames.length - 1, Math.floor(state.frame)));
  const frame = animation.frames[state.frame];
  if (!frame) return;
  $("timeline").value = state.frame;
  $("frame-label").textContent = `${state.frame + 1} / ${animation.frames.length}`;
  $("events").textContent = frame.events.length ? frame.events.join(", ") : "无";
  const visibleElements = frame.elements.filter(isElementVisible);
  $("element-count").textContent = `${visibleElements.length} / ${frame.elements.length}`;
  updateStateDetails(frame);
  const list = $("parts-list");
  const signature = visibleElements.map(partKey).join("|");
  if (list.dataset.signature !== signature) {
    list.replaceChildren();
    for (const element of visibleElements) list.append(document.createElement("button"));
    list.dataset.signature = signature;
  }
  visibleElements.forEach((element, index) => updatePartButton(list.children[index], element));
  if (state.selectedPart && !visibleElements.some((element) => partKey(element) === state.selectedPart)) {
    state.selectedPart = null;
    $("part-image").hidden = true;
    $("part-json").textContent = "当前帧没有先前选中的部件";
  }
  state.dirty = true;
}

function fitView() {
  if (!state.animation) return;
  const boxes = state.animation.frames.map((frame) => frame.bbox).filter((box) => box[2] > 0 && box[3] > 0);
  if (!boxes.length) return;
  const minX = Math.min(...boxes.map((box) => box[0] - box[2] / 2));
  const minY = Math.min(...boxes.map((box) => box[1] - box[3] / 2));
  const maxX = Math.max(...boxes.map((box) => box[0] + box[2] / 2));
  const maxY = Math.max(...boxes.map((box) => box[1] + box[3] / 2));
  state.cx = (minX + maxX) / 2;
  state.cy = (minY + maxY) / 2;
  state.scale = Math.max(0.1, Math.min(3,
    state.width / Math.max(100, maxX - minX + 100),
    state.height / Math.max(100, maxY - minY + 100)));
  $("zoom").value = Math.round(state.scale * 100);
  state.dirty = true;
}

function analyzeAnimation(animation, index) {
  let localName = animation.full_name;
  let facing = "";
  const suffixes = ["facing248", "facing5", "down", "up", "left", "right"].sort((a, b) => b.length - a.length);
  for (const suffix of suffixes) {
    if (localName.endsWith(`_${suffix}`)) {
      facing = suffix;
      localName = localName.slice(0, -suffix.length - 1);
      break;
    }
  }
  let phase = "main";
  for (const candidate of ["pre", "loop", "pst", "lag"]) {
    const match = /(^|_)(pre|loop|pst|lag)(?=_|$)/.exec(localName);
    if (match) {
      phase = match[2];
      localName = `${localName.slice(0, match.index)}${match[1] ? "" : ""}${localName.slice(match.index + match[0].length)}`.replace(/^_+|_+$/g, "").replace(/__+/g, "_");
      break;
    }
  }
  const key = `${localName}|${facing}`;
  return { index, animation, family: localName, facing, phase, localName: `${localName}${phase === "main" ? "" : `_${phase}`}`, key };
}

function buildGroups() {
  state.groups = new Map();
  state.animationMeta = state.bank.animations.map(analyzeAnimation);
  for (const meta of state.animationMeta) {
    if (!state.groups.has(meta.key)) {
      state.groups.set(meta.key, { key: meta.key, family: meta.family, facing: meta.facing, items: [] });
    }
    state.groups.get(meta.key).items.push(meta);
  }
  for (const group of state.groups.values()) {
    group.items.sort((a, b) => PHASE_ORDER.indexOf(a.phase) - PHASE_ORDER.indexOf(b.phase) || a.index - b.index);
  }
}

function groupLabel(group) {
  return `${group.family} · ${FACING_LABELS[group.facing] || group.facing}`;
}

function statePairs(group) {
  if (!state.stategraph) return [];
  const pairs = [];
  const seen = new Set();
  for (const graphState of state.stategraph.states) {
    for (const call of graphState.animations) {
      const resolved = call.literal || (call.variable ? group.family + call.suffix : null);
      const item = group.items.find((candidate) => candidate.localName === resolved);
      if (!item) continue;
      const key = `${graphState.name}:${item.index}:${call.line}`;
      if (!seen.has(key)) {
        seen.add(key);
        pairs.push({ state: graphState, item, call });
      }
    }
  }
  return pairs;
}

function graphEdges(stateName) {
  const graphState = state.statesByName.get(stateName);
  return [...(graphState?.transitions || []), ...state.globalTransitions];
}

function findStatePath(start, target) {
  if (start === target) return [start];
  const queue = [[start]];
  const visited = new Set([start]);
  while (queue.length) {
    const path = queue.shift();
    for (const edge of graphEdges(path[path.length - 1])) {
      if (visited.has(edge.target) || !state.statesByName.has(edge.target)) continue;
      const next = [...path, edge.target];
      if (edge.target === target) return next;
      visited.add(edge.target);
      queue.push(next);
    }
  }
  return null;
}

function appendSequenceItem(frames, pair) {
  const { item } = pair;
  const repeats = item.phase === "loop" ? Math.max(0, Math.min(9999, Number($("loop-frames").value) || 0)) : 1;
  for (let repeat = 0; repeat < repeats; repeat++) {
    item.animation.frames.forEach((frame, frameIndex) => {
      frames.push({
        ...frame,
        _state: pair.state?.name || null,
        _phase: item.phase,
        _sourceAnimation: item.animation.full_name,
        _sourceFrame: frameIndex,
      });
    });
  }
}

function fallbackSequence(group) {
  const frames = [];
  const path = [];
  for (const item of group.items) {
    const graphState = stateForMeta(item);
    if (graphState && !path.includes(graphState.name)) path.push(graphState.name);
    appendSequenceItem(frames, { item, state: graphState });
  }
  return { frames, statePath: path.length ? path : group.items.map((item) => PHASE_LABELS[item.phase]), source: "files" };
}

function stateMachineSequence(group) {
  const pairs = statePairs(group);
  const pre = pairs.find((pair) => pair.item.phase === "pre");
  const middle = pairs.find((pair) => pair.item.phase === "loop") || pairs.find((pair) => pair.item.phase === "main");
  const end = pairs.find((pair) => pair.item.phase === "pst") || pairs.find((pair) => pair.item.phase === "lag");
  if (!pre || !middle || !end) return fallbackSequence(group);
  const firstPath = findStatePath(pre.state.name, middle.state.name);
  const secondPath = findStatePath(middle.state.name, end.state.name);
  if (!firstPath || !secondPath) return fallbackSequence(group);
  const path = [...firstPath, ...secondPath.slice(1)];
  const frames = [];
  for (const stateName of path) {
    const matching = pairs.filter((pair) => pair.state.name === stateName)
      .sort((a, b) => a.call.line - b.call.line);
    for (const pair of matching) appendSequenceItem(frames, pair);
  }
  if (!frames.length) return fallbackSequence(group);
  return { frames, statePath: path, source: "stategraph" };
}

function updateLoopControl(group, reset = true) {
  const loop = group?.items.find((item) => item.phase === "loop");
  $("loop-frames").disabled = !loop;
  $("loop-frames-label").classList.toggle("disabled", !loop);
  if (loop && reset) $("loop-frames").value = loop.animation.frames.length;
}

function playGroup(group) {
  if (!group) return;
  const changed = state.currentGroup !== group;
  state.currentGroup = group;
  autoEquipment(group.family);
  updateLoopControl(group, changed);
  const sequence = stateMachineSequence(group);
  const animation = {
    full_name: `${groupLabel(group)}（完整）`,
    name: group.family,
    isSequence: true,
    sequenceSource: sequence.source,
    statePath: sequence.statePath,
    frame_rate: group.items[0].animation.frame_rate,
    frames: sequence.frames,
  };
  activateAnimation(animation, group);
}

function activateAnimation(animation, group) {
  state.animation = animation;
  state.currentGroup = group;
  state.frame = 0;
  state.selectedPart = null;
  $("current-animation").textContent = animation.full_name;
  $("frame-rate").textContent = `${animation.frame_rate} fps`;
  $("timeline").max = Math.max(0, animation.frames.length - 1);
  $("part-image").hidden = true;
  $("part-json").textContent = "点击当前帧部件查看详情";
  document.querySelectorAll(".animation-item").forEach((button) => {
    button.classList.toggle("active", state.bank.animations[Number(button.dataset.index)] === animation);
  });
  document.querySelectorAll(".group-play").forEach((button) => {
    button.classList.toggle("active", animation.isSequence && button.dataset.group === group.key);
  });
  updateFrameDetails();
  fitView();
}

function selectAnimation(index, forceSingle = false) {
  if (!state.bank || !state.bank.animations[index]) return;
  const meta = state.animationMeta[index];
  const group = state.groups.get(meta.key);
  state.currentGroup = group;
  autoEquipment(group.family);
  updateLoopControl(group);
  if ($("full-sequence").checked && !forceSingle) {
    playGroup(group);
    return;
  }
  const animation = state.bank.animations[index];
  animation._index = index;
  activateAnimation(animation, group);
}

function renderAnimationList() {
  const query = $("animation-search").value.toLowerCase();
  const list = $("animation-list");
  list.replaceChildren();
  let count = 0;
  const groups = [...state.groups.values()].sort((a, b) => a.family.localeCompare(b.family) || a.facing.localeCompare(b.facing));
  for (const group of groups) {
    const items = group.items.filter((item) => item.animation.full_name.toLowerCase().includes(query) || group.family.toLowerCase().includes(query));
    if (!items.length) continue;
    count += items.length;
    const details = document.createElement("details");
    details.className = "animation-group";
    details.open = Boolean(query) || group === state.currentGroup;
    const summary = document.createElement("summary");
    const title = document.createElement("span");
    title.textContent = groupLabel(group);
    const number = document.createElement("span");
    number.className = "group-count";
    number.textContent = `${items.length}`;
    summary.append(title, number);
    details.append(summary);
    if (group.items.length > 1) {
      const play = document.createElement("button");
      play.className = "group-play";
      play.dataset.group = group.key;
      play.textContent = "按完整动作播放";
      play.classList.toggle("active", state.animation?.isSequence && group === state.currentGroup);
      play.addEventListener("click", () => {
        $("full-sequence").checked = true;
        playGroup(group);
      });
      details.append(play);
    }
    for (const item of items) {
      const button = document.createElement("button");
      button.className = "animation-item";
      button.dataset.index = item.index;
      button.textContent = `${PHASE_LABELS[item.phase]} · ${item.animation.full_name}`;
      button.title = `${item.animation.frames.length} 帧 · ${item.animation.frame_rate} fps`;
      button.classList.toggle("active", state.animation === item.animation);
      button.addEventListener("click", () => selectAnimation(item.index));
      details.append(button);
      count += 0;
    }
    list.append(details);
  }
  $("animation-count").textContent = `${count} 个动画 · ${groups.length} 个动作组`;
}

async function loadBank(index) {
  $("loading").classList.remove("hidden");
  $("loading").textContent = "正在载入动画包…";
  const entry = state.manifest.animations[index];
  $("bank-select").value = String(index);
  state.bank = await fetchJson(`/data/${entry.path}`);
  state.bank.animations.sort((a, b) => a.full_name.localeCompare(b.full_name));
  buildGroups();
  const preferred = ["idle_down", "idle", "idle_loop", "run_pre_up", "run_pre_down", "run_pre"];
  let selected = preferred.map((name) => state.bank.animations.findIndex((animation) => animation.full_name === name))
    .find((animationIndex) => animationIndex >= 0) ?? 0;
  selectAnimation(selected);
  renderAnimationList();
  $("loading").classList.add("hidden");
}

function setPlaying(value) {
  state.playing = value;
  $("play-toggle").textContent = value ? "暂停" : "播放";
}

function stepFrame(delta) {
  if (!state.animation) return;
  setPlaying(false);
  const count = state.animation.frames.length;
  state.frame = (Math.floor(state.frame) + delta + count) % count;
  updateFrameDetails();
}

$("play-toggle").addEventListener("click", () => setPlaying(!state.playing));
$("previous-frame").addEventListener("click", () => stepFrame(-1));
$("next-frame").addEventListener("click", () => stepFrame(1));
$("timeline").addEventListener("input", (event) => {
  setPlaying(false);
  state.frame = Number(event.target.value);
  updateFrameDetails();
});
$("speed").addEventListener("change", (event) => { state.speed = Number(event.target.value); });
$("equipment").addEventListener("change", (event) => setEquipment(event.target.value));
$("zoom").addEventListener("input", (event) => { state.scale = Number(event.target.value) / 100; state.dirty = true; });
$("fit-view").addEventListener("click", fitView);
$("show-grid").addEventListener("change", () => { state.dirty = true; });
$("show-labels").addEventListener("change", () => { state.dirty = true; });
$("show-alternates").addEventListener("change", () => { if (state.animation) updateFrameDetails(); });
$("isolate-part").addEventListener("change", () => { state.dirty = true; });
$("bank-select").addEventListener("change", (event) => loadBank(Number(event.target.value)).catch(showError));
$("animation-search").addEventListener("input", renderAnimationList);
$("full-sequence").addEventListener("change", (event) => {
  if (event.target.checked) playGroup(state.currentGroup);
  else if (state.currentGroup) {
    const item = state.currentGroup.items.find((candidate) => candidate.phase === "main") || state.currentGroup.items[0];
    selectAnimation(item.index, true);
  }
});
$("loop-frames").addEventListener("change", () => {
  if (state.animation?.isSequence && state.currentGroup) playGroup(state.currentGroup);
});
$("export-frame").addEventListener("click", () => {
  canvas.toBlob((blob) => {
    if (!blob) return;
    const link = document.createElement("a");
    link.href = URL.createObjectURL(blob);
    const name = state.animation.full_name.replace(/[^A-Za-z0-9_-]+/g, "_");
    link.download = `${state.manifest.character}_${name}_${String(state.frame).padStart(3, "0")}.png`;
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 1000);
  });
});

canvas.addEventListener("wheel", (event) => {
  event.preventDefault();
  const rect = canvas.getBoundingClientRect();
  const x = event.clientX - rect.left;
  const y = event.clientY - rect.top;
  const worldX = state.cx + (x - state.width / 2) / state.scale;
  const worldY = state.cy + (y - state.height / 2) / state.scale;
  state.scale = Math.max(0.1, Math.min(4, state.scale * Math.exp(-event.deltaY * 0.001)));
  state.cx = worldX - (x - state.width / 2) / state.scale;
  state.cy = worldY - (y - state.height / 2) / state.scale;
  $("zoom").value = Math.round(state.scale * 100);
  state.dirty = true;
}, { passive: false });

let drag = null;
canvas.addEventListener("pointerdown", (event) => {
  drag = { x: event.clientX, y: event.clientY };
  canvas.setPointerCapture(event.pointerId);
});
canvas.addEventListener("pointermove", (event) => {
  if (!drag) return;
  state.cx -= (event.clientX - drag.x) / state.scale;
  state.cy -= (event.clientY - drag.y) / state.scale;
  drag = { x: event.clientX, y: event.clientY };
  state.dirty = true;
});
canvas.addEventListener("pointerup", () => { drag = null; });
canvas.addEventListener("pointercancel", () => { drag = null; });

window.addEventListener("keydown", (event) => {
  if (["INPUT", "SELECT", "TEXTAREA"].includes(document.activeElement.tagName)) return;
  if (event.code === "Space") { event.preventDefault(); setPlaying(!state.playing); }
  if (event.code === "ArrowLeft") { event.preventDefault(); stepFrame(-1); }
  if (event.code === "ArrowRight") { event.preventDefault(); stepFrame(1); }
});
new ResizeObserver(resizeCanvas).observe($("canvas-wrap"));

let previousTime = performance.now();
function tick(now) {
  const elapsed = Math.min(0.1, (now - previousTime) / 1000);
  previousTime = now;
  if (state.playing && state.animation && state.animation.frames.length) {
    const count = state.animation.frames.length;
    const next = state.frame + elapsed * state.animation.frame_rate * state.speed;
    if (next >= count) {
      if ($("loop").checked) state.frame = next % count;
      else { state.frame = count - 1; setPlaying(false); }
    } else state.frame = next;
    const integerFrame = Math.floor(state.frame);
    if (integerFrame !== Math.floor(Number($("timeline").value))) {
      state.frame = integerFrame;
      updateFrameDetails();
    }
  }
  if (state.dirty) {
    state.dirty = false;
    render().catch(showError);
  }
  requestAnimationFrame(tick);
}

function showError(error) {
  console.error(error);
  $("loading").classList.remove("hidden");
  $("loading").textContent = "载入失败，请重新解包角色后刷新页面；技术详情见控制台。";
}

async function init() {
  const manifest = await fetchJson("/data/manifest.json");
  [state.build, state.stategraph] = await Promise.all([
    fetchJson("/data/build.json"),
    manifest.stategraph ? fetchJson(`/data/${manifest.stategraph}`) : Promise.resolve(null),
  ]);
  state.manifest = manifest;
  state.statesByName = new Map(state.stategraph?.states.map((graphState) => [graphState.name, graphState]) || []);
  state.globalTransitions = state.stategraph?.global_events.flatMap((event) => event.transitions) || [];
  document.title = `${state.manifest.character} · DST 动画预览`;
  $("subtitle").textContent = `${state.manifest.character} · ${state.manifest.sprite_count} 张部件精灵图 · 原生 Klei 动画`;
  state.manifest.animations.forEach((entry, index) => {
    const option = document.createElement("option");
    option.value = index;
    option.textContent = `${entry.name} (${entry.count})`;
    $("bank-select").append(option);
  });
  for (const equipment of state.manifest.equipment || []) {
    const option = document.createElement("option");
    option.value = equipment.id;
    option.textContent = equipment.name;
    $("equipment").append(option);
  }
  const defaultBank = state.manifest.animations.findIndex((entry) => entry.name === "player_idles");
  await loadBank(defaultBank >= 0 ? defaultBank : 0);
  requestAnimationFrame(tick);
}

init().catch(showError);
