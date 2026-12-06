const positions = new Map([
  ["Frore Ciele", [1, 1]],
  ["Sacred Ordalia Grove", [1, 2]],
  ["Karst City", [2, 2]],
  ["Subterranean Grave", [2, 1]],
  ["Whiteleaf Memorial Park", [3, 1]],
  ["Forlorn Monastery", [2, 3]],
  ["Cinder Chambers", [3, 3]],
  ["Royal Pinacotheca", [2, 4]],
  ["Karst Castle", [3, 4]],
]);
const map = document.querySelector("#map");
const paths = document.querySelector("#paths");
const layout = document.querySelector("#layout");
const connection = document.querySelector("#connection");
const progress = document.querySelector("#progress");
const missingOnly = document.querySelector("#missing-only");
const buttons = new Map();
const highlighted = new Map();
let selected = "Sacred Ordalia Grove";
let snapshot;
let lastSnapshot;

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

function drawPaths() {
  if (layout.hidden) return;
  const bounds = map.getBoundingClientRect();
  const scale = window.devicePixelRatio;
  paths.width = Math.round(bounds.width * scale);
  paths.height = Math.round(bounds.height * scale);
  paths.style.width = `${bounds.width}px`;
  paths.style.height = `${bounds.height}px`;
  const pen = paths.getContext("2d");
  pen.scale(scale, scale);
  pen.strokeStyle = "#a783a4";
  pen.lineWidth = 2;
  function center(button) {
    const rect = button.getBoundingClientRect();
    return [rect.left + rect.width / 2 - bounds.left, rect.top + rect.height / 2 - bounds.top];
  }
  for (const region of snapshot.regions) {
    for (const target of region.exits) {
      if (!buttons.has(target)) continue;
      pen.beginPath();
      pen.moveTo(...center(buttons.get(region.name)));
      pen.lineTo(...center(buttons.get(target)));
      pen.stroke();
    }
  }
}

function render() {
  const {checks, status} = snapshot;
  if (status === "disconnected") {
    connection.textContent = "Connect the Momodora client to an Archipelago slot.";
    progress.textContent = "";
    layout.hidden = true;
    return;
  }
  layout.hidden = false;
  connection.textContent = status === "syncing" ? "Syncing slot inventory…" : "Connected to Archipelago";
  const collected = checks.filter(check => check.collected).length;
  progress.textContent = `${collected} / ${checks.length} collected · ${checks.length - collected} missing`;

  const groups = new Map(snapshot.regions.map(region => [region.name, []]));
  for (const check of checks) {
    if (!groups.has(check.region)) groups.set(check.region, []);
    groups.get(check.region).push(check);
  }
  if (!groups.has(selected)) selected = groups.keys().next().value;
  for (const [region, button] of buttons) {
    if (!groups.has(region)) {
      button.remove();
      buttons.delete(region);
    }
  }
  for (const [region, regionChecks] of groups) {
    let button = buttons.get(region);
    if (!button) {
      button = element("button", "", "region");
      button.type = "button";
      const position = positions.get(region);
      if (position) [button.style.gridRow, button.style.gridColumn] = position;
      button.addEventListener("click", () => { selected = region; render(); });
      map.append(button);
      buttons.set(region, button);
    }
    button.setAttribute("aria-pressed", String(region === selected));
    const remaining = regionChecks.filter(check => !check.collected).length;
    const markers = element("span", "", "markers");
    for (const check of regionChecks) {
      const [style, label] = checkState(check);
      const dot = element("span", "", `marker ${style}`);
      if (highlighted.has(check.id)) dot.classList.add("recent");
      dot.title = `${check.name} · ${label}`;
      markers.append(dot);
    }
    button.replaceChildren(element("span", region), element("small", `${remaining} missing`), markers);
  }
  document.querySelector("#region-title").textContent = selected;
  const list = document.querySelector("#checks");
  list.replaceChildren();
  for (const check of groups.get(selected) ?? []) {
    if (missingOnly.checked && check.collected) continue;
    const [style, label] = checkState(check);
    const row = element("li", check.name);
    if (highlighted.has(check.id)) row.classList.add("recent");
    row.append(element("span", label, `check-state ${style}`));
    list.append(row);
  }
  if (!list.childElementCount) list.append(element("li", "No checks to show."));
  drawPaths();
}

async function refresh() {
  try {
    const response = await fetch("/state.json", {signal: AbortSignal.timeout(3000)});
    if (!response.ok) throw new Error("Map state unavailable");
    const next = await response.json();
    const now = Date.now();
    if (next.session !== snapshot?.session) {
      highlighted.clear();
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

missingOnly.addEventListener("change", render);
new ResizeObserver(drawPaths).observe(map);
refresh();
