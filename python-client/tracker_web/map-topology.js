// Infer room shapes and exits from the packaged map art. Wide seams join tiles into a
// single shape, while doorway seams connect separate shapes.

// The source art uses white walls, gray doorposts, and a gold save bell.
const sourceAreas = new Map([
  ["#009321", "Sacred Ordalia Grove"],
  ["#284662", "Karst City"],
  ["#061013", "Forlorn Monastery"],
  ["#69705a", "Whiteleaf Memorial Park"],
  ["#60152c", "Subterranean Grave"],
  ["#ad6c19", "Cinder Chambers"],
  ["#2a0b15", "Royal Pinacotheca"],
  ["#21211f", "Karst Castle"],
  ["#df2424", "Castle bridge"],
]);

// Build tile and room graphs and anchor known game room IDs to their shapes.
function mapTopology({colors, pieces}, knownRooms) {
  const tiles = new Map();
  for (const [left, top, rectangles] of pieces) {
    const key = `${left},${top}`;
    const grid = Array.from({length: 8}, () => Array(8));
    let sourceArea;
    for (const [color, x, y, width, height] of rectangles) {
      const fill = colors[color];
      sourceArea ??= sourceAreas.get(fill);
      for (let row = y / 8; row < (y + height) / 8; row++) {
        for (let column = x / 8; column < (x + width) / 8; column++) grid[row][column] = fill;
      }
    }
    tiles.set(key, {
      left, top, sourceArea, joins: [], doors: [],
      edges: [grid[0], grid.map(row => row[7]), grid[7], grid.map(row => row[0])],
    });
  }

  // Classify one tile edge using the wall opening and doorpost colors in the source art.
  function opening(edge) {
    const open = color => sourceAreas.has(color);
    if (edge.slice(1, 7).every(open)) return "wide";
    if (edge[2] === "#b9b8ac" && edge[5] === "#b9b8ac" && open(edge[3]) && open(edge[4])) return "door";
    return "wall";
  }

  // Require both sides of a seam to agree before treating it as traversable.
  for (const [key, tile] of tiles) {
    for (const [side, dx, dy] of [[1, 64, 0], [2, 0, 64]]) {
      const neighborKey = `${tile.left + dx},${tile.top + dy}`;
      const neighbor = tiles.get(neighborKey);
      if (!neighbor) continue;
      const type = opening(tile.edges[side]);
      const opposite = opening(neighbor.edges[(side + 2) % 4]);
      if (type !== opposite || type === "wall") continue;
      const edge = type === "wide" ? "joins" : "doors";
      tile[edge].push(neighborKey);
      neighbor[edge].push(key);
    }
  }

  const groups = new Map();
  for (const [key, tile] of tiles) {
    if (tile.group) continue;
    const group = {key, tiles: [key], exits: new Set(), area: tile.sourceArea};
    groups.set(key, group);
    tile.group = group;
    for (const member of group.tiles) {
      for (const join of tiles.get(member).joins) {
        if (tiles.get(join).group) continue;
        tiles.get(join).group = group;
        group.tiles.push(join);
      }
    }
  }
  for (const group of groups.values()) {
    for (const member of group.tiles) {
      for (const door of tiles.get(member).doors) {
        const destination = tiles.get(door).group;
        if (destination !== group) group.exits.add(destination.key);
      }
    }
  }
  for (const [room, origin] of Object.entries(knownRooms)) {
    const tile = tiles.get(origin.join(","));
    if (tile) {
      tile.group.room = Number(room);
      tile.group.anchor = origin.join(",");
    }
  }

  // Measure distance through green rooms to distinguish two areas that share a source color.
  function greenDistances(rooms) {
    const queue = rooms.map(room => tiles.get(knownRooms[room]?.join(","))?.group.key).filter(Boolean);
    const distances = new Map(queue.map(key => [key, 0]));
    for (const key of queue) {
      for (const exit of groups.get(key).exits) {
        if (distances.has(exit) || groups.get(exit).area !== "Sacred Ordalia Grove") continue;
        distances.set(exit, distances.get(key) + 1);
        queue.push(exit);
      }
    }
    return distances;
  }
  const grove = greenDistances([25, 37, 39, 40, 41, 46, 47, 50, 52, 53, 73]);
  const frore = greenDistances([56, 58, 60]);
  for (const group of groups.values()) {
    if (group.area === "Sacred Ordalia Grove" && (frore.get(group.key) ?? Infinity) < (grove.get(group.key) ?? Infinity)) {
      group.area = "Frore Ciele";
    }
  }
  return {tiles, groups};
}
