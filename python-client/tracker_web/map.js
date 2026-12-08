const map = document.querySelector("#map");
const mapPieces = document.querySelector("#map-pieces");
const roomMapping = new RoomMapping(mapPieces);
const inspectPieces = document.querySelector("#inspect-pieces");
const restorePieces = document.querySelector("#restore-pieces");
const followPlayer = document.querySelector("#follow-player");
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
const pieceSize = 64;
const bellColor = "#feaa2c";
const bellTops = new Map();
const highlighted = new Map();
const dots = new Map();
const rows = new Map();
let roomPieces = {};
let sourceRooms = {};
let snapshot;
let lastSnapshot;
let selected;
let zoom = 1;
let followedGroup;

function element(tag, text, className) {
  const node = document.createElement(tag);
  node.textContent = text;
  if (className) node.className = className;
  return node;
}

function svgElement(tag, attributes) {
  const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [name, value] of Object.entries(attributes)) node.setAttribute(name, value);
  return node;
}

function renderPieces({colors, pieces}) {
  const bellColorIndex = colors.indexOf(bellColor);
  bellTops.clear();
  const topology = mapTopology({colors, pieces}, roomPieces);
  roomMapping.topology = topology;
  const areaLegend = document.querySelector("#area-legend");
  for (const [area, color] of areaFills) {
    const label = element("span", area, "area-swatch");
    label.style.setProperty("--area-color", color);
    areaLegend.append(label);
  }
  const fragment = document.createDocumentFragment();
  for (const [left, top, rectangles] of pieces) {
    const key = `${left},${top}`;
    const {group} = topology.tiles.get(key);
    const room = group.room;
    const piece = svgElement("g", {class: "piece", transform: `translate(${left} ${top})`});
    const bell = rectangles.find(([color]) => color === bellColorIndex);
    if (bell && group.anchor === key) bellTops.set(String(room), top + bell[2]);
    const label = room === undefined ? `Map piece at ${left}, ${top}` : `Room ${room}`;
    const description = [label, group.area, bell && "save bell"].filter(Boolean).join(", ");
    piece.dataset.description = description;
    piece.dataset.tile = `${left},${top}`;
    if (room !== undefined) piece.dataset.room = room;
    if (group.area) piece.dataset.area = group.area;
    const art = svgElement("g", {class: "piece-art"});
    for (const [color, x, y, width, height] of rectangles) {
      const source = colors[color];
      const fill = sourceAreas.has(source) ? areaFills.get(group.area) ?? source : source;
      art.append(svgElement("rect", {x, y, width, height, fill}));
    }
    const boundary = svgElement("rect", {class: "piece-boundary", width: pieceSize, height: pieceSize});
    const title = svgElement("title", {});
    title.textContent = description;
    boundary.append(title);
    piece.append(art, boundary);
    const roomLabel = svgElement("text", {class: "piece-label", x: pieceSize / 2, y: 22});
    roomLabel.textContent = room ?? "";
    piece.append(roomLabel);
    fragment.append(piece);
  }
  mapPieces.replaceChildren(fragment);
}

function togglePiece(piece) {
  const hidden = piece.classList.toggle("is-hidden");
  piece.setAttribute("aria-pressed", String(!hidden));
  restorePieces.disabled = !mapPieces.querySelector(".is-hidden");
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

function playerGroup() {
  const room = snapshot?.current_room;
  if (!Number.isInteger(room) || !roomMapping.topology) return;
  return roomMapping.groupForRoom(room)
    ?? [...roomMapping.topology.groups.values()].find(group => roomMapping.markedRoom(group) === room);
}

function updateFollowPlayer() {
  const group = followPlayer.checked ? playerGroup() : undefined;
  if (group === followedGroup) return;
  followedGroup = group;
  if (!group) return;
  const tiles = group.tiles.map(key => roomMapping.topology.tiles.get(key));
  const x = (Math.min(...tiles.map(tile => tile.left)) + Math.max(...tiles.map(tile => tile.left)) + pieceSize) / 2;
  const y = (Math.min(...tiles.map(tile => tile.top)) + Math.max(...tiles.map(tile => tile.top)) + pieceSize) / 2;
  if (zoom === 1) setZoom(2.25, false);
  viewport.scrollLeft = x / mapWidth * map.offsetWidth - viewport.clientWidth / 2;
  viewport.scrollTop = y / mapHeight * map.offsetHeight - viewport.clientHeight / 2;
}

followPlayer.addEventListener("change", updateFollowPlayer);

function selectCheck(check, fromMap) {
  selected = check.id;
  renderChecks();
  if (fromMap) {
    const row = rows.get(selected);
    row?.focus({preventScroll: true});
    if (row) list.scrollTop = row.offsetTop - list.offsetTop - list.clientHeight / 3;
  } else {
    const dot = dots.get(selected)?.values().next().value;
    if (dot) {
      viewport.scrollLeft = dot.parentElement.offsetLeft - viewport.clientWidth / 2;
      viewport.scrollTop = dot.parentElement.offsetTop - viewport.clientHeight / 2;
      dot.focus({preventScroll: true});
    }
  }
}

function mappedRooms(check) {
  return [sourceRooms[check.source]].flat().filter(room => roomPieces[room]);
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
    for (const room of mappedRooms(check)) {
      if (!groups.has(room)) groups.set(room, []);
      groups.get(room).push(check);
    }
  }
  const focusData = document.activeElement?.dataset;
  const focusOnMap = markers.contains(document.activeElement);
  const focusInList = list.contains(document.activeElement);
  const scroll = list.scrollTop;
  dots.clear();
  rows.clear();
  markers.replaceChildren();
  list.replaceChildren();
  for (const [room, roomChecks] of groups) {
    const [left, top] = roomPieces[room];
    const cluster = element("div", "", "cluster");
    const bellTop = bellTops.get(String(room));
    cluster.classList.toggle("above-bell", bellTop !== undefined);
    cluster.style.left = `${100 * (left + pieceSize / 2) / mapWidth}%`;
    cluster.style.top = `${100 * (bellTop ?? (top + pieceSize / 2)) / mapHeight}%`;
    for (const check of roomChecks) {
      const [style, label] = checkState(check);
      const dot = element("button", "", `marker ${style}`);
      dot.type = "button";
      dot.dataset.checkId = check.id;
      dot.dataset.room = String(room);
      const shared = mappedRooms(check).length > 1 ? " · Shared shop check" : "";
      dot.title = `${check.name} · Room ${room} · ${label}${shared}`;
      dot.setAttribute("aria-label", dot.title);
      dot.setAttribute("aria-pressed", String(check.id === selected));
      if (highlighted.has(check.id)) dot.classList.add("recent");
      dot.addEventListener("click", () => selectCheck(check, true));
      cluster.append(dot);
      if (!dots.has(check.id)) dots.set(check.id, new Map());
      dots.get(check.id).set(String(room), dot);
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
    const rooms = mappedRooms(check);
    let roomLabel = "No map pin";
    if (rooms.length === 1) roomLabel = `room ${rooms[0]}`;
    if (rooms.length > 1) roomLabel = `shared shop check · rooms ${rooms.join(", ")}`;
    row.append(name, element("span", `${check.region} · ${roomLabel}`, "check-room"),
      element("span", label, `check-state ${style}`));
    if (highlighted.has(check.id)) row.classList.add("recent");
    list.append(row);
    rows.set(check.id, name);
  }
  if (!list.childElementCount) list.append(element("li", "No checks to show."));
  list.scrollTop = scroll;
  if (focusOnMap) dots.get(Number(focusData.checkId))?.get(focusData.room)?.focus({preventScroll: true});
  if (focusInList) rows.get(Number(focusData.checkId))?.focus({preventScroll: true});
}

function render() {
  const {checks, status, current_room: room} = snapshot;
  const currentRoom = document.querySelector("#current-room");
  currentRoom.hidden = status === "disconnected";
  currentRoom.textContent = Number.isInteger(room) ? `Current room: ${room}` : "Current room unavailable";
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
    roomMapping.observe(next);
    updateFollowPlayer();
    if (fingerprint !== lastSnapshot || expired) render();
    lastSnapshot = fingerprint;
  } catch {
    connection.textContent = "Map updates unavailable. Retrying…";
    followedGroup = undefined;
    document.querySelector("#current-room").hidden = true;
    lastSnapshot = undefined;
  } finally {
    setTimeout(refresh, 1000);
  }
}

function updatePieceControls() {
  const inspecting = inspectPieces.checked || roomMapping.enabled.checked;
  mapPieces.classList.toggle("inspecting", inspecting);
  for (const piece of mapPieces.children) {
    if (inspecting) {
      piece.setAttribute("tabindex", "0");
      piece.setAttribute("role", "button");
      piece.setAttribute("aria-label", piece.dataset.description);
      if (!roomMapping.enabled.checked) piece.setAttribute("aria-pressed", String(!piece.classList.contains("is-hidden")));
      else piece.removeAttribute("aria-pressed");
    } else {
      for (const name of ["tabindex", "role", "aria-label", "aria-pressed"]) piece.removeAttribute(name);
    }
  }
}
inspectPieces.addEventListener("change", updatePieceControls);
roomMapping.enabled.addEventListener("change", updatePieceControls);
function activatePiece(piece) {
  if (roomMapping.enabled.checked) roomMapping.select(piece);
  else if (inspectPieces.checked) togglePiece(piece);
}
mapPieces.addEventListener("click", event => {
  const piece = event.target.closest(".piece");
  if (piece) activatePiece(piece);
});
mapPieces.addEventListener("keydown", event => {
  if ((inspectPieces.checked || roomMapping.enabled.checked) && ["Enter", " "].includes(event.key) && event.target.matches(".piece")) {
    event.preventDefault();
    activatePiece(event.target);
  }
});
restorePieces.addEventListener("click", () => {
  for (const piece of mapPieces.querySelectorAll(".is-hidden")) togglePiece(piece);
  inspectPieces.focus();
});
document.querySelector("#zoom-out").addEventListener("click", () => setZoom(zoom / 1.5));
document.querySelector("#fit").addEventListener("click", () => setZoom(1, false));
document.querySelector("#zoom-in").addEventListener("click", () => setZoom(zoom * 1.5));
missingOnly.addEventListener("change", renderChecks);
regionFilter.addEventListener("change", renderChecks);
setZoom(1, false);
async function loadMapData(path) {
  const response = await fetch(path);
  if (!response.ok) throw new Error(`Map data unavailable: ${path}`);
  return response.json();
}

inspectPieces.disabled = true;
Promise.all([loadMapData("/rooms.json"), loadMapData("/map-pieces.json")])
  .then(([{rooms, sources}, pieces]) => {
    roomPieces = rooms;
    sourceRooms = sources;
    renderPieces(pieces);
    inspectPieces.disabled = false;
    roomMapping.load().then(updateFollowPlayer);
    renderChecks();
  })
  .catch(() => { mapError.hidden = false; mapError.textContent = "Map layout unavailable."; });
refresh();

const palette = document.querySelector("#palette");
const paletteInputs = [...palette.querySelectorAll('input[type="color"]')];
const paletteButtons = [...palette.querySelectorAll("button")];
const paletteStatus = document.querySelector("#palette-status");
const rootStyle = document.documentElement.style;
const defaultStyles = getComputedStyle(document.documentElement);
const defaultColors = Object.fromEntries(paletteInputs.map(input => [
  input.name, defaultStyles.getPropertyValue(`--check-${input.name}`).trim(),
]));

function applyPalette(colors) {
  for (const input of paletteInputs) {
    input.value = colors[input.name] ?? defaultColors[input.name];
    rootStyle.setProperty(`--check-${input.name}`, input.value);
  }
}

async function savePalette(colors, message) {
  for (const button of paletteButtons) button.disabled = true;
  paletteStatus.textContent = "Saving…";
  try {
    const response = await fetch("/palette.json", {
      method: "PUT",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify(colors),
    });
    if (!response.ok) throw new Error("Palette write failed");
    paletteStatus.textContent = message;
  } catch {
    paletteStatus.textContent = "Could not save colors. Try again.";
  } finally {
    for (const button of paletteButtons) button.disabled = false;
  }
}

applyPalette({});
for (const input of paletteInputs) {
  input.disabled = true;
  input.addEventListener("input", () => {
    rootStyle.setProperty(`--check-${input.name}`, input.value);
    paletteStatus.textContent = "";
  });
}
for (const button of paletteButtons) button.disabled = true;
fetch("/palette.json")
  .then(response => {
    if (!response.ok) throw new Error("Palette unavailable");
    return response.json();
  })
  .then(applyPalette)
  .catch(() => { paletteStatus.textContent = "Could not load saved colors."; })
  .finally(() => {
    for (const control of [...paletteInputs, ...paletteButtons]) control.disabled = false;
  });
palette.addEventListener("submit", event => {
  event.preventDefault();
  const colors = Object.fromEntries(paletteInputs.map(input => [input.name, input.value]));
  savePalette(colors, "Colors saved.");
});
document.querySelector("#reset-palette").addEventListener("click", () => {
  applyPalette({});
  savePalette({}, "Default colors restored.");
});
