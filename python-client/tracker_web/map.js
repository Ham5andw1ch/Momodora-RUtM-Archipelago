const map = document.querySelector("#map");
const mapImage = document.querySelector("#map-image");
const viewport = document.querySelector(".map-scroll");
const markers = document.querySelector("#markers");
const list = document.querySelector("#checks");
const regionFilter = document.querySelector("#region");
const missingOnly = document.querySelector("#missing-only");
const connection = document.querySelector("#connection");
const progress = document.querySelector("#progress");
const mapError = document.querySelector("#map-error");
const mapWidth = 4960;
const mapHeight = 2480;
const highlighted = new Map();
const dots = new Map();
const rows = new Map();
let positions = {};
let snapshot;
let lastSnapshot;
let selected;
let zoom = 1;

function element(tag, text, className) {
  const node = document.createElement(tag);
  node.textContent = text;
  if (className) node.className = className;
  return node;
}

function checkState(check) {
  if (check.collected) return ["collected", "Collected"];
  const logic = {in: "In logic", out: "Out of logic"}[check.logic] ?? "Logic unavailable";
  if (check.trick) return ["trick", `${logic} · ${check.trick}`];
  return [check.logic ?? "unknown", logic];
}

function setZoom(value, center = true) {
  const x = (viewport.scrollLeft + viewport.clientWidth / 2) / map.offsetWidth;
  const y = (viewport.scrollTop + viewport.clientHeight / 2) / map.offsetHeight;
  zoom = Math.max(1, Math.min(8, value));
  document.querySelector("#zoom-out").disabled = zoom === 1;
  document.querySelector("#zoom-in").disabled = zoom === 8;
  map.style.width = `${zoom * 100}%`;
  if (center && Number.isFinite(x) && Number.isFinite(y)) {
    viewport.scrollLeft = x * map.offsetWidth - viewport.clientWidth / 2;
    viewport.scrollTop = y * map.offsetHeight - viewport.clientHeight / 2;
  }
}

function selectCheck(check, fromMap) {
  selected = check.id;
  renderChecks();
  if (fromMap) {
    const row = rows.get(selected);
    row?.focus({preventScroll: true});
    if (row) list.scrollTop = row.offsetTop - list.offsetTop - list.clientHeight / 3;
  } else {
    const dot = dots.get(selected);
    if (dot) {
      viewport.scrollLeft = dot.parentElement.offsetLeft - viewport.clientWidth / 2;
      viewport.scrollTop = dot.parentElement.offsetTop - viewport.clientHeight / 2;
      dot.focus({preventScroll: true});
    }
  }
}

function renderChecks() {
  const {checks = [], regions = []} = snapshot ?? {};
  const regionNames = [...new Set([...regions, ...checks.map(check => check.region)])];
  const region = regionFilter.value;
  if (JSON.stringify(regionNames) !== regionFilter.dataset.regions) {
    regionFilter.replaceChildren(new Option("All regions", ""), ...regionNames.map(name => new Option(name)));
    regionFilter.value = regionNames.includes(region) ? region : "";
    regionFilter.dataset.regions = JSON.stringify(regionNames);
  }
  const visible = checks.filter(check =>
    (!regionFilter.value || check.region === regionFilter.value) && (!missingOnly.checked || !check.collected));
  const groups = new Map();
  for (const check of visible) {
    const position = positions[check.source];
    if (position) {
      const [x, y, room] = position;
      if (!groups.has(room)) groups.set(room, {x, y, checks: []});
      groups.get(room).checks.push(check);
    }
  }
  const focusId = document.activeElement?.dataset.checkId;
  const focusOnMap = markers.contains(document.activeElement);
  const focusInList = list.contains(document.activeElement);
  const scroll = list.scrollTop;
  dots.clear();
  rows.clear();
  markers.replaceChildren();
  list.replaceChildren();
  for (const {x, y, checks: roomChecks} of groups.values()) {
    const cluster = element("div", "", "cluster");
    cluster.style.left = `${100 * x / mapWidth}%`;
    cluster.style.top = `${100 * y / mapHeight}%`;
    for (const check of roomChecks) {
      const [style, label] = checkState(check);
      const dot = element("button", "", `marker ${style}`);
      dot.type = "button";
      dot.dataset.checkId = check.id;
      dot.title = `${check.name} · ${label}`;
      dot.setAttribute("aria-label", dot.title);
      dot.setAttribute("aria-pressed", String(check.id === selected));
      if (highlighted.has(check.id)) dot.classList.add("recent");
      dot.addEventListener("click", () => selectCheck(check, true));
      cluster.append(dot);
      dots.set(check.id, dot);
    }
    markers.append(cluster);
  }
  for (const check of visible) {
    const [style, label] = checkState(check);
    const row = element("li", "");
    const name = element("button", check.name, "check-name");
    name.type = "button";
    name.dataset.checkId = check.id;
    name.setAttribute("aria-pressed", String(check.id === selected));
    name.addEventListener("click", () => selectCheck(check, false));
    const position = positions[check.source];
    const roomLabel = position ? `room ${position[2]}` : "No map pin";
    row.append(name, element("span", `${check.region} · ${roomLabel}`, "check-room"),
      element("span", label, `check-state ${style}`));
    if (highlighted.has(check.id)) row.classList.add("recent");
    list.append(row);
    rows.set(check.id, name);
  }
  if (!list.childElementCount) list.append(element("li", "No checks to show."));
  list.scrollTop = scroll;
  if (focusOnMap) dots.get(Number(focusId))?.focus({preventScroll: true});
  if (focusInList) rows.get(Number(focusId))?.focus({preventScroll: true});
}

function render() {
  const {checks, status} = snapshot;
  document.querySelector("#filters").hidden = status === "disconnected";
  if (status === "disconnected") {
    connection.textContent = "Connect the Momodora client to an Archipelago slot.";
    progress.textContent = "";
  } else {
    connection.textContent = status === "syncing" ? "Syncing slot inventory…" : "Connected to Archipelago";
    const collected = checks.filter(check => check.collected).length;
    progress.textContent = `${collected} / ${checks.length} collected · ${checks.length - collected} missing`;
  }
  renderChecks();
}

async function refresh() {
  try {
    const response = await fetch("/state.json", {signal: AbortSignal.timeout(3000)});
    if (!response.ok) throw new Error("Map state unavailable");
    const next = await response.json();
    const now = Date.now();
    if (next.session !== snapshot?.session) {
      highlighted.clear();
      selected = undefined;
    } else if (next.session) {
      const missing = new Set(snapshot.checks.filter(check => !check.collected).map(check => check.id));
      for (const check of next.checks) {
        if (check.collected && missing.has(check.id)) highlighted.set(check.id, now + 4500);
      }
    }
    let expired = false;
    for (const [id, deadline] of highlighted) {
      if (deadline <= now) expired = highlighted.delete(id) || expired;
    }
    const fingerprint = JSON.stringify(next);
    snapshot = next;
    if (fingerprint !== lastSnapshot || expired) render();
    lastSnapshot = fingerprint;
  } catch {
    connection.textContent = "Map updates unavailable. Retrying…";
    lastSnapshot = undefined;
  } finally {
    setTimeout(refresh, 1000);
  }
}

function showMapError() {
  mapError.hidden = false;
  viewport.hidden = true;
}

mapImage.addEventListener("error", showMapError);
if (mapImage.complete && !mapImage.naturalWidth) showMapError();
document.querySelector("#zoom-out").addEventListener("click", () => setZoom(zoom / 1.5));
document.querySelector("#fit").addEventListener("click", () => setZoom(1, false));
document.querySelector("#zoom-in").addEventListener("click", () => setZoom(zoom * 1.5));
missingOnly.addEventListener("change", renderChecks);
regionFilter.addEventListener("change", renderChecks);
setZoom(1, false);
fetch("/rooms.json")
  .then(response => {
    if (!response.ok) throw new Error("Room coordinates unavailable");
    return response.json();
  })
  .then(data => { positions = data; renderChecks(); })
  .catch(() => { mapError.hidden = false; mapError.textContent = "Room coordinates unavailable."; });
refresh();
