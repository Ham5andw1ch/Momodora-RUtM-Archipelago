// Manage the room-mapping editor. Manual assignments and deductions from observed room
// transitions use the same tile topology, but only confirmed assignments are exported
// as room labels.

class RoomMapping {
  constructor(mapPieces) {
    this.mapPieces = mapPieces;
    this.enabled = document.querySelector("#map-rooms");
    this.panel = document.querySelector("#room-mapping");
    this.tally = document.querySelector("#mapping-tally");
    this.status = document.querySelector("#mapping-status");
    this.editor = document.querySelector("#mapping-editor");
    this.room = document.querySelector("#mapping-room");
    this.clear = document.querySelector("#mapping-clear");
    this.useLive = document.querySelector("#mapping-use-live");
    this.accept = document.querySelector("#mapping-accept");
    this.acceptAll = document.querySelector("#mapping-accept-all");
    this.dismiss = document.querySelector("#mapping-dismiss");
    this.editExits = document.querySelector("#mapping-exits");
    this.resetExits = document.querySelector("#mapping-reset-exits");
    this.saveExits = document.querySelector("#mapping-save-exits");
    this.cancelExits = document.querySelector("#mapping-cancel-exits");
    this.retry = document.querySelector("#mapping-retry");
    this.enabled.addEventListener("change", () => {
      this.draftExits = null;
      this.lastTransition = this.latest?.room_transitions?.at(-1)?.[0] ?? 0;
      this.refreshEditor();
      this.updateTiles();
    });
    this.editor.addEventListener("submit", event => {
      event.preventDefault();
      if (this.room.value !== "") this.assign(this.room.valueAsNumber);
    });
    this.useLive.addEventListener("click", () => this.assign(this.latest.current_room));
    this.clear.addEventListener("click", () => {
      const group = this.group(this.selected);
      const existing = this.groupForRoom(group.room);
      if (existing && existing !== group) {
        this.status.textContent = `Room ${group.room} is already assigned to another room shape.`;
        return;
      }
      this.clearField(group, "room");
      this.room.value = group.room ?? "";
      this.changed();
    });
    this.accept.addEventListener("click", () => this.assign(this.suggestion(this.group(this.selected)).room));
    this.acceptAll.addEventListener("click", () => this.confirmAll());
    this.dismiss.addEventListener("click", () => {
      this.clearField(this.group(this.selected), "suggestion");
      this.changed();
    });
    this.editExits.addEventListener("click", () => {
      this.draftExits = new Set(this.exits(this.group(this.selected)));
      this.refreshEditor();
      this.updateTiles();
    });
    this.resetExits.addEventListener("click", () => {
      this.clearField(this.group(this.selected), "exits");
      this.changed();
    });
    this.cancelExits.addEventListener("click", () => {
      this.draftExits = null;
      this.refreshEditor();
      this.updateTiles();
    });
    this.saveExits.addEventListener("click", () => {
      this.clearField(this.group(this.selected), "exits");
      this.data.tiles[this.selected] = {...this.entry(this.selected), exits: [...this.draftExits].sort()};
      this.draftExits = null;
      this.changed();
    });
    this.retry.addEventListener("click", () => this.save());
    document.querySelector("#mapping-export").addEventListener("click", () => this.export());
  }

  // Read saved editor data and bundled map geometry before enabling edits.
  async load() {
    try {
      const response = await fetch("/room-mapping.json");
      if (!response.ok) throw new Error("Room mapping unavailable");
      this.data = await response.json();
      this.enabled.disabled = false;
    } catch {
      document.querySelector("#map-error").hidden = false;
      document.querySelector("#map-error").textContent = "Could not load room annotations. Reload to try again.";
    }
  }

  entry(tile) {
    return this.data?.tiles[tile] ?? {};
  }

  group(key) {
    return this.topology?.tiles.get(key)?.group;
  }

  manualRooms(group) {
    const rooms = new Set(group.tiles.map(tile => this.entry(tile).room).filter(room => room !== undefined));
    // An older tile assignment can disagree with a bundled label on another tile of this shape.
    if (rooms.size && group.anchor && this.entry(group.anchor).room === undefined) rooms.add(group.room);
    return [...rooms];
  }

  roomAt(group) {
    const manual = this.manualRooms(group);
    if (manual.length > 1) return undefined;
    return manual[0] ?? group.room;
  }

  groupForRoom(room) {
    if (room === undefined) return undefined;
    return Array.from(this.topology.groups.values()).find(group => this.roomAt(group) === room);
  }

  suggestion(group) {
    return group.tiles.map(tile => this.entry(tile).suggestion).find(Boolean);
  }

  exitOverrides(group) {
    return group.tiles.flatMap(tile => this.entry(tile).exits ? [this.entry(tile).exits] : []);
  }

  exits(group) {
    const overrides = this.exitOverrides(group);
    if (!overrides.length) return group.exits;
    return new Set(overrides.flat().map(tile => this.group(tile)?.key).filter(key => key && key !== group.key));
  }

  clearField(group, field) {
    for (const tile of group.tiles) {
      const entry = this.entry(tile);
      delete entry[field];
      if (!Object.keys(entry).length) delete this.data.tiles[tile];
    }
  }

  select(tile) {
    const group = this.group(tile.dataset.tile);
    const key = group.key;
    if (this.draftExits) {
      if (key === this.selected) return;
      if (this.draftExits.has(key)) this.draftExits.delete(key);
      else this.draftExits.add(key);
      this.refreshEditor();
    } else {
      this.selected = key;
      this.selectedTile = tile.dataset.tile;
      this.room.value = this.roomAt(group) ?? "";
      this.refreshEditor();
      this.room.focus({preventScroll: true});
    }
    this.updateTiles();
  }

  // Reject duplicate room IDs before applying a manual assignment.
  assign(room) {
    if (!Number.isInteger(room) || room < 0 || room > 2147483647) return;
    const group = this.group(this.selected);
    const existing = this.groupForRoom(room);
    if (existing && existing !== group) {
      this.status.textContent = `Room ${room} is already assigned to the shape at ${existing.key}.`;
      return;
    }
    this.recordRoom(group, room, this.selectedTile);
    this.room.value = room;
    this.changed();
  }

  // Replace conflicting labels and suggestions when assigning a room to its shape.
  recordRoom(group, room, tile) {
    this.clearField(group, "room");
    this.clearField(group, "suggestion");
    const anchor = group.anchor ?? tile;
    this.data.tiles[anchor] = {...this.entry(anchor), room};
    for (const other of Object.values(this.data.tiles)) {
      if (other.suggestion?.room === room) delete other.suggestion;
    }
  }

  // Find suggestions with a unique room ID and an unassigned target.
  confirmableSuggestions() {
    const pending = [];
    const counts = new Map();
    for (const group of this.topology.groups.values()) {
      const room = this.suggestion(group)?.room;
      if (room === undefined || this.roomAt(group) !== undefined || this.manualRooms(group).length > 1) continue;
      counts.set(room, (counts.get(room) ?? 0) + 1);
      pending.push({group, room});
    }
    return pending.filter(({room}) => counts.get(room) === 1 && !this.groupForRoom(room));
  }

  // Commit the suggestions that are unambiguous at the time of confirmation.
  confirmAll() {
    if (this.draftExits) return;
    const pending = this.confirmableSuggestions();
    if (!pending.length) return;
    for (const {group, room} of pending) this.recordRoom(group, room, group.key);
    if (this.selected) this.room.value = this.roomAt(this.group(this.selected)) ?? "";
    this.changed();
  }

  // Process only unseen room transitions from the same position session.
  observe(snapshot) {
    const transitions = snapshot.room_transitions ?? [];
    const sameSession = snapshot.position_session === this.latest?.position_session;
    this.latest = snapshot;
    const unseen = transitions.filter(([number]) => number > this.lastTransition);
    this.lastTransition = transitions.at(-1)?.[0] ?? 0;
    if (!this.enabled.checked) return;
    let changed = false;
    if (sameSession && !this.draftExits) {
      for (const [, from, to] of unseen) {
        if (this.suggest(from, to)) changed = true;
      }
    }
    if (changed) this.changed();
    else {
      this.useLive.disabled = Boolean(this.draftExits) || !Number.isInteger(snapshot.current_room);
      this.updateTiles();
    }
  }

  markedRoom(group) {
    if (this.manualRooms(group).length > 1) return undefined;
    return this.roomAt(group) ?? this.suggestion(group)?.room;
  }

  // Infer a room assignment when a known room has exactly one unknown exit.
  suggest(from, to) {
    const groups = [...this.topology.groups.values()];
    const origin = groups.find(group => this.markedRoom(group) === from);
    if (!origin || groups.some(group => this.markedRoom(group) === to)) return false;
    const exits = [...this.exits(origin)].map(key => this.group(key));
    const unmarked = exits.filter(group => this.markedRoom(group) === undefined);
    if (unmarked.length !== 1) return false;
    const [target] = unmarked;
    if (this.manualRooms(target).length > 1 || this.suggestion(target)) return false;

    // Store the assignments that made the last exit unique so edits can
    // invalidate this deduction later.
    const requires = Object.fromEntries([origin, ...exits.filter(group => group !== target)]
      .map(group => [group.key, this.markedRoom(group)]));
    this.data.tiles[target.key] = {...this.entry(target.key), suggestion: {from, room: to, requires}};
    return true;
  }

  // Invalidate deductions whose prerequisites no longer match the editor.
  pruneSuggestions() {
    // Removing a prerequisite can invalidate several successive deductions.
    let removed;
    do {
      removed = false;
      for (const entry of Object.values(this.data.tiles)) {
        const requires = entry.suggestion?.requires;
        if (requires && Object.entries(requires).some(([key, room]) => this.markedRoom(this.group(key)) !== room)) {
          delete entry.suggestion;
          removed = true;
        }
      }
    } while (removed);
  }

  // Show the controls that apply to the selected shape and editing mode.
  refreshEditor() {
    this.panel.hidden = !this.enabled.checked;
    if (this.enabled.checked) {
      const groups = [...this.topology.groups.values()];
      const marked = groups.filter(group => this.markedRoom(group) !== undefined);
      const suggested = marked.filter(group => this.roomAt(group) === undefined).length;
      const confirmable = this.confirmableSuggestions().length;
      this.acceptAll.disabled = Boolean(this.draftExits) || !confirmable;
      this.acceptAll.textContent = confirmable ? `Confirm all suggestions (${confirmable})` : "Confirm all suggestions";
      const percentage = (100 * marked.length / groups.length).toFixed(1);
      this.tally.textContent = `Marked ${marked.length} · Unmarked ${groups.length - marked.length} · ${percentage}% mapped`
        + (suggested ? ` · ${suggested} suggested` : "");
    }
    this.editor.hidden = !this.selected;
    if (!this.selected) return;
    const group = this.group(this.selected);
    const manual = this.manualRooms(group);
    const suggestion = this.suggestion(group);
    const exits = this.exits(group);
    const editing = Boolean(this.draftExits);
    this.room.disabled = editing;
    this.useLive.disabled = editing || !Number.isInteger(this.latest?.current_room);
    document.querySelector("#mapping-assign").disabled = editing;
    const summary = [group.area, `${group.tiles.length} ${group.tiles.length === 1 ? "tile" : "tiles"}`, this.selectedTile];
    if (manual.length > 1) summary.push(`Conflicting saved room IDs: ${manual.join(", ")}`);
    document.querySelector("#mapping-tile").textContent = summary.filter(Boolean).join(" · ");
    this.clear.hidden = !manual.length || editing;
    this.accept.hidden = !suggestion || editing || this.roomAt(group) !== undefined || manual.length > 1;
    this.dismiss.hidden = !suggestion || editing;
    if (suggestion) this.accept.textContent = `Confirm room ${suggestion.room} (from ${suggestion.from})`;
    this.editExits.hidden = editing;
    this.editExits.textContent = `Edit exits (${exits.size})`;
    this.resetExits.hidden = editing || !this.exitOverrides(group).length;
    this.saveExits.hidden = this.cancelExits.hidden = !editing;
    if (editing) this.saveExits.textContent = `Save complete exit list (${this.draftExits.size})`;
    document.querySelector("#mapping-exit-help").hidden = !editing;
  }

  // Redraw tile styles for assignments, suggestions, and exit editing.
  updateTiles() {
    const enabled = this.enabled.checked;
    const exits = this.draftExits ?? (this.selected ? this.exits(this.group(this.selected)) : new Set());
    this.mapPieces.classList.toggle("mapping", enabled);
    for (const tile of this.mapPieces.children) {
      const group = this.group(tile.dataset.tile);
      const room = this.roomAt(group);
      const suggestion = room === undefined ? this.suggestion(group)?.room : undefined;
      const conflict = this.manualRooms(group).length > 1;
      const label = tile.querySelector(".piece-label");
      const draftLabel = conflict ? "!" : suggestion !== undefined ? `${suggestion}?` : room;
      label.textContent = (enabled ? draftLabel : tile.dataset.room) ?? "";
      const description = enabled && room !== undefined
        ? [`Room ${room}`, group.area].filter(Boolean).join(", ") : tile.dataset.description;
      const title = enabled && suggestion !== undefined ? `${description}, suggested room ${suggestion}` : description;
      tile.querySelector("title").textContent = title;
      tile.setAttribute("aria-label", title);
      tile.classList.toggle("mapping-selected", enabled && group.key === this.selected);
      tile.classList.toggle("mapping-exit", enabled && exits.has(group.key));
      tile.classList.toggle("mapping-suggestion", enabled && suggestion !== undefined);
      tile.classList.toggle("mapping-current", enabled && room !== undefined && room === this.latest?.current_room);
    }
  }

  // Recompute the editor state and persist the resulting mapping.
  changed() {
    this.pruneSuggestions();
    this.refreshEditor();
    this.updateTiles();
    this.dirty = true;
    this.save();
  }

  // Persist editor data and surface any save failures to the mapper.
  async save() {
    if (this.saving) return;
    this.saving = true;
    this.retry.hidden = true;
    try {
      // An edit during a PUT marks the draft dirty again. Wait for the server
      // revision before sending any later edit.
      while (this.dirty) {
        this.dirty = false;
        this.status.textContent = "Saving annotations…";
        const response = await fetch("/room-mapping.json", {
          method: "PUT",
          headers: {"Content-Type": "application/json"},
          body: JSON.stringify(this.data),
        });
        if (response.status === 409) {
          this.dirty = true;
          this.status.textContent = "Another tab saved changes. Export this tab’s work before reloading.";
          return;
        }
        if (!response.ok) throw new Error("Room mapping write failed");
        this.data.revision = (await response.json()).revision;
        this.status.textContent = "Annotations saved";
      }
    } catch {
      this.dirty = true;
      this.retry.hidden = false;
      this.status.textContent = "Could not save annotations. Retry or export your work.";
    } finally {
      this.saving = false;
    }
  }

  // Export a mapping draft for incorporating confirmed room labels into the bundled data.
  export() {
    const rooms = {};
    const room_tiles = {};
    const exits = {};
    const suggestions = [];
    const conflicts = [];
    const origin = key => key.split(",").map(Number);
    for (const group of this.topology.groups.values()) {
      const room = this.roomAt(group);
      const manual = this.manualRooms(group);
      const members = group.tiles.map(origin);
      if (manual.length > 1) conflicts.push({rooms: manual, tiles: members});
      if (room !== undefined) {
        const anchor = group.anchor ?? group.tiles.find(tile => this.entry(tile).room === room);
        rooms[room] = origin(anchor);
        room_tiles[room] = members;
      }
      exits[group.key] = [...this.exits(group)].map(origin);
      for (const tile of group.tiles) {
        const suggestion = this.entry(tile).suggestion;
        if (suggestion) suggestions.push({...suggestion, origin: origin(group.key), tiles: members});
      }
    }
    const file = new Blob([JSON.stringify({version: 2, rooms, room_tiles, exits, suggestions, conflicts}, null, 2) + "\n"],
      {type: "application/json"});
    const url = URL.createObjectURL(file);
    const link = document.createElement("a");
    link.href = url;
    link.download = "momodora-room-mapping.json";
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
}
