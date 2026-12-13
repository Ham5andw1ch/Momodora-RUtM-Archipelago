// Render the Item Tracker from two inputs: packaged map geometry and live slot
// snapshots. This module owns browser state, selection, filters, zoom, and the follow-
// player view.

const map = document.querySelector("#map");
const mapPieces = document.querySelector("#map-pieces");
const showRoomNumbers = document.querySelector("#show-room-numbers");
const showWholeMap = document.querySelector("#show-whole-map");
const followPlayer = document.querySelector("#follow-player");
const viewport = document.querySelector(".map-scroll");
const markers = document.querySelector("#markers");
const list = document.querySelector("#checks");
const checksPanel = list.closest("details");
const playerPanel = document.querySelector(".player-panel");
const portrait = matchMedia("(orientation: portrait)");
const regionFilter = document.querySelector("#region");
const showCollected = document.querySelector("#show-collected");
const showOutOfLogic = document.querySelector("#show-out-of-logic");
const connection = document.querySelector("#connection");
const mapError = document.querySelector("#map-error");
const mapWidth = 4960;
const mapHeight = 2480;
const pieceSize = 64;
const bellColor = "#feaa2c";
const bellTops = new Map();
const highlighted = new Map();
const dots = new Map();
const rows = new Map();
let topology;
let roomPieces = {};
let sourceRooms = {};
let snapshot;
let visitedRooms = new Set();
let lastSnapshot;
let selected;
let zoom = 1;
let followedGroup;

// Set labels as text because names received from a room can contain arbitrary characters.
function element(tag, text, className) {
  const node = document.createElement(tag);
  node.textContent = text;
  if (className) node.className = className;
  return node;
}

// Create geometry in the SVG namespace so the browser treats positions as map coordinates.
function svgElement(tag, attributes) {
  const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [name, value] of Object.entries(attributes)) node.setAttribute(name, value);
  return node;
}

// Use a stable CSS variable name for each area's user-editable color.
function areaProperty(area) {
  return `--area-${area.toLowerCase().replaceAll(" ", "-")}`;
}

// Join map art with room topology and create the SVG used by exploration and check overlays.
function renderPieces({colors, pieces}, areaColors) {
  const bellColorIndex = colors.indexOf(bellColor);
  bellTops.clear();
  topology = mapTopology({colors, pieces}, roomPieces);
  const fragment = document.createDocumentFragment();
  for (const [left, top, rectangles] of pieces) {
    const key = `${left},${top}`;
    const {group} = topology.tiles.get(key);
    const room = group.room;
    const piece = svgElement("g", {class: "piece", transform: `translate(${left} ${top})`});
    const bell = rectangles.find(([color]) => color === bellColorIndex);
    if (bell && group.anchor === key) bellTops.set(String(room), top + bell[2]);
    piece.dataset.tile = key;
    if (room !== undefined) piece.dataset.room = room;
    const art = svgElement("g", {class: "piece-art"});
    for (const [color, x, y, width, height] of rectangles) {
      const source = colors[color];
      const areaColor = sourceAreas.has(source) ? areaColors[group.area] : undefined;
      const fill = areaColor ? `var(${areaProperty(group.area)}, ${areaColor})` : source;
      art.append(svgElement("rect", {x, y, width, height, fill}));
    }
    piece.append(art);
    fragment.append(piece);
  }
  mapPieces.replaceChildren(fragment);
}

function togglePiece(piece, hidden = !piece.classList.contains("is-hidden")) {
  piece.classList.toggle("is-hidden", hidden);
}

// Use confirmed exploration unless the player requests the whole map.
function roomVisible(room) {
  return showWholeMap.checked || visitedRooms.has(Number(room));
}

// Show the current room immediately, even before its visit appears in the stored history.
function renderExploration(currentGroup) {
  for (const piece of mapPieces.children) {
    const isCurrent = currentGroup !== undefined && topology.tiles.get(piece.dataset.tile).group === currentGroup;
    togglePiece(piece, !isCurrent && !roomVisible(piece.dataset.room));
    piece.classList.toggle("is-current", isCurrent);
  }
}

// Translate server confirmation and reachability into marker styling and accessible text.
function checkState(check) {
  if (check.collected) return ["collected", "Collected"];
  const logic = {in: "In logic", out: "Out of logic"}[check.logic] ?? "Logic unavailable";
  if (check.trick) return ["trick", `${logic} · ${check.trick}`];
  return [check.logic ?? "unknown", logic];
}

// Keep the map point at the center of the viewport stable as its rendered size changes.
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

// Translate the current game room into the corresponding group of map tiles.
function playerGroup() {
  const room = snapshot?.current_room;
  if (snapshot?.status === "disconnected" || !Number.isInteger(room) || !topology || !roomPieces[room]) return;
  return topology.tiles.get(roomPieces[room].join(","))?.group;
}

// Scroll when the player moves to a different mapped room.
function updateFollowPlayer() {
  const group = followPlayer.checked ? playerGroup() : undefined;
  if (group === followedGroup) return;
  followedGroup = group;
  if (!group) return;
  const tiles = group.tiles.map(key => topology.tiles.get(key));
  const x = (Math.min(...tiles.map(tile => tile.left)) + Math.max(...tiles.map(tile => tile.left)) + pieceSize) / 2;
  const y = (Math.min(...tiles.map(tile => tile.top)) + Math.max(...tiles.map(tile => tile.top)) + pieceSize) / 2;
  if (zoom === 1) setZoom(2.25, false);
  viewport.scrollLeft = x / mapWidth * map.offsetWidth - viewport.clientWidth / 2;
  viewport.scrollTop = y / mapHeight * map.offsetHeight - viewport.clientHeight / 2;
}

followPlayer.addEventListener("change", updateFollowPlayer);

// Choose the compact panel layout when the browser is in portrait orientation.
function updatePanelLayout() {
  playerPanel.open = checksPanel.open = !portrait.matches;
}

portrait.addEventListener("change", updatePanelLayout);
updatePanelLayout();

// Synchronize selection between the check list and the map.
function selectCheck(check, fromMap) {
  selected = check.id;
  renderChecks();
  if (fromMap) {
    const row = rows.get(selected);
    if (row) {
      checksPanel.open = true;
      row.focus({preventScroll: true});
      list.scrollTop = row.offsetTop - list.offsetTop - list.clientHeight / 3;
    }
  } else {
    const dot = dots.get(selected)?.values().next().value;
    if (dot) {
      viewport.scrollLeft = dot.parentElement.offsetLeft - viewport.clientWidth / 2;
      viewport.scrollTop = dot.parentElement.offsetTop - viewport.clientHeight / 2;
      dot.focus({preventScroll: true});
    }
  }
}

// Resolve a check's source to the room IDs used by the map.
function mappedRooms(check) {
  return [sourceRooms[check.source]].flat().filter(room => roomPieces[room] && roomVisible(room));
}

// Build the filtered list and map markers from the same snapshot.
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
    (showWholeMap.checked || mappedRooms(check).length > 0) &&
    (!regionFilter.value || check.region === regionFilter.value) &&
    (check.collected ? showCollected.checked : showOutOfLogic.checked || check.logic !== "out"));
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
      const roomLabel = showRoomNumbers.checked ? ` · Room ${room}` : "";
      dot.title = `${check.name}${roomLabel} · ${label}${shared}`;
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
    const details = [check.region];
    if (!rooms.length) details.push("No map pin");
    if (rooms.length > 1) details.push("Shared shop check");
    if (showRoomNumbers.checked && rooms.length) {
      details.push(rooms.length === 1 ? `Room ${rooms[0]}` : `Rooms ${rooms.join(", ")}`);
    }
    row.append(name, element("span", details.join(" · "), "check-room"),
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

// Show slot identity, progress, and confirmed inventory from the snapshot.
function renderPlayer() {
  const {slot_name, seed_name, checks = [], inventory, status} = snapshot ?? {};
  const connected = status === "connected" || status === "syncing";
  document.querySelector("#slot-name").textContent = slot_name || "—";
  document.querySelector("#seed-name").textContent = seed_name || "—";
  document.querySelector("#check-count").textContent = connected
    ? `${checks.filter(check => check.collected).length} / ${checks.length}` : "—";
  const rooms = Object.keys(roomPieces);
  const explored = rooms.filter(room => visitedRooms.has(Number(room))).length;
  document.querySelector("#map-percent").textContent = connected && rooms.length
    ? `${(100 * explored / rooms.length).toFixed(1)}%` : "—";

  const inventoryStatus = document.querySelector("#inventory-status");
  inventoryStatus.hidden = Boolean(inventory?.length);
  inventoryStatus.textContent = !connected ? "Connect to a slot."
    : !inventory ? "Syncing inventory…" : "No items received.";
  const inventoryList = document.querySelector("#player-inventory");
  inventoryList.replaceChildren(...(inventory ?? []).map(({name, quantity}) => {
    const item = element("li", "");
    item.append(element("span", name));
    if (quantity > 1) item.append(element("span", `×${quantity}`, "inventory-quantity"));
    return item;
  }));
}

// Refresh the browser views sharing the current snapshot.
function render() {
  const {status, current_room: room} = snapshot ?? {status: "disconnected"};
  renderPlayer();
  renderExploration(playerGroup());
  const currentRoom = document.querySelector("#current-room");
  currentRoom.hidden = !showRoomNumbers.checked || status === "disconnected";
  currentRoom.textContent = Number.isInteger(room) ? `Current Room: ${room}` : "Current Room: Unavailable";
  document.querySelector("#filters").hidden = status === "disconnected";
  if (status === "disconnected") {
    connection.textContent = "Connect the Momodora RUtM Client to an Archipelago slot.";
  } else {
    connection.textContent = snapshot.preview ? "Preview · sample data"
      : status === "syncing" ? "Syncing slot inventory…" : "Connected to Archipelago";

  }
  renderChecks();
}

// Poll the local tracker without overlapping requests and highlight newly confirmed checks.
async function refresh() {
  try {
    const response = await fetch("/state.json", {signal: AbortSignal.timeout(3000)});
    if (!response.ok) throw new Error("Map state unavailable");
    const next = await response.json();
    const now = Date.now();
    // A slot change invalidates the old comparison. Otherwise a difference
    // between two unrelated check lists could look like a new confirmation.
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
    visitedRooms = new Set(next.visited_rooms ?? []);
    if (fingerprint !== lastSnapshot || expired) render();
    updateFollowPlayer();
    lastSnapshot = fingerprint;
  } catch {
    connection.textContent = "Map updates unavailable. Retrying…";
    if (snapshot) snapshot = {...snapshot, current_room: null};
    followedGroup = undefined;
    renderExploration();
    document.querySelector("#current-room").hidden = true;
    lastSnapshot = undefined;
  } finally {
    // Schedule the next request only after the current request has finished.
    setTimeout(refresh, 1000);
  }
}

document.querySelector("#zoom-out").addEventListener("click", () => setZoom(zoom / 1.5));
document.querySelector("#fit").addEventListener("click", () => setZoom(1, false));
document.querySelector("#zoom-in").addEventListener("click", () => setZoom(zoom * 1.5));
showRoomNumbers.addEventListener("change", render);
showWholeMap.addEventListener("change", render);
showCollected.addEventListener("change", renderChecks);
showOutOfLogic.addEventListener("change", renderChecks);
regionFilter.addEventListener("change", renderChecks);
setZoom(1, false);
// Fetch a packaged map data file and surface failures before parsing.
async function loadMapData(path) {
  const response = await fetch(path);
  if (!response.ok) throw new Error(`Map data unavailable: ${path}`);
  return response.json();
}

Promise.all([loadMapData("/rooms.json"), loadMapData("/map-pieces.json"), loadMapData("/area-colors.json")])
  .then(([{rooms, sources}, pieces, areaColors]) => {
    roomPieces = rooms;
    sourceRooms = sources;
    configurePalette(areaColors);
    renderPieces(pieces, areaColors);
    render();
    updateFollowPlayer();
  })
  .catch(() => { mapError.hidden = false; mapError.textContent = "Map layout unavailable."; });
refresh();

const settings = document.querySelector("#settings");
document.addEventListener("click", event => {
  if (settings.open && !settings.contains(event.target)) settings.open = false;
});
settings.addEventListener("keydown", event => {
  if (event.key !== "Escape" || !settings.open) return;
  settings.open = false;
  settings.querySelector("summary").focus();
});

// Bind the color editor to CSS variables used by the map and check markers.
function configurePalette(areaColors) {
  const palette = document.querySelector("#palette");
  const areaInputs = document.querySelector("#area-colors");
  for (const area of Object.keys(areaColors)) {
    const label = element("label", area);
    const input = document.createElement("input");
    input.type = "color";
    input.name = `area:${area}`;
    label.append(input);
    areaInputs.append(label);
  }
  const paletteInputs = [...palette.querySelectorAll('input[type="color"]')];
  const paletteButtons = [...palette.querySelectorAll("button")];
  const paletteStatus = document.querySelector("#palette-status");
  const rootStyle = document.documentElement.style;
  const defaultStyles = getComputedStyle(document.documentElement);
  function colorProperty(name) {
    return name.startsWith("area:") ? areaProperty(name.slice(5)) : `--check-${name}`;
  }

  const defaultColors = Object.fromEntries(paletteInputs.map(({name}) => [
    name, name.startsWith("area:") ? areaColors[name.slice(5)] : defaultStyles.getPropertyValue(colorProperty(name)).trim(),
  ]));

  function applyPalette(colors) {
    for (const input of paletteInputs) {
      input.value = colors[input.name] ?? defaultColors[input.name];
      rootStyle.setProperty(colorProperty(input.name), input.value);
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
      rootStyle.setProperty(colorProperty(input.name), input.value);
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
}
