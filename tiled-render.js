// Keep neural inference bounded while blending overlapping tiles at full resolution.
function positions(length, tileSize, stride) {
  if (length <= tileSize) return [0];
  const starts = [];
  for (let start = 0; start < length - tileSize; start += stride) starts.push(start);
  starts.push(length - tileSize);
  return starts;
}

export async function renderTiled(pixels, shape, render, onProgress = () => {}) {
  const [, height, width, channels] = shape;
  if (channels !== 3 || pixels.length !== height * width * 3 || height % 4 || width % 4) {
    throw new Error('Invalid image dimensions for tiled rendering.');
  }
  const tileSize = 512;
  const overlap = 128;
  const tileHeight = Math.min(tileSize, height);
  const tileWidth = Math.min(tileSize, width);
  const rows = positions(height, tileSize, tileSize - overlap);
  const columns = positions(width, tileSize, tileSize - overlap);
  const output = new Float32Array(pixels.length);
  const weights = new Float32Array(width * height);
  let completed = 0;
  for (const top of rows) {
    for (const left of columns) {
      const tile = new Float32Array(tileHeight * tileWidth * 3);
      for (let y = 0; y < tileHeight; y++) {
        const source = ((top + y) * width + left) * 3;
        tile.set(pixels.subarray(source, source + tileWidth * 3), y * tileWidth * 3);
      }
      const rendered = await render(tile, [1, tileHeight, tileWidth, 3]);
      if (rendered.length !== tile.length) throw new Error('Unexpected model output size.');
      for (let y = 0; y < tileHeight; y++) {
        const vertical = Math.min(1, top ? (y + 1) / overlap : 1, top + tileHeight < height ? (tileHeight - y) / overlap : 1);
        for (let x = 0; x < tileWidth; x++) {
          const weight = vertical * Math.min(1, left ? (x + 1) / overlap : 1, left + tileWidth < width ? (tileWidth - x) / overlap : 1);
          const destination = (top + y) * width + left + x;
          const source = (y * tileWidth + x) * 3;
          weights[destination] += weight;
          for (let c = 0; c < 3; c++) output[destination * 3 + c] += rendered[source + c] * weight;
        }
      }
      onProgress(++completed, rows.length * columns.length);
      // Let the browser paint progress and handle user events between tiles.
      await new Promise(resolve => setTimeout(resolve, 0));
    }
  }
  for (let i = 0; i < weights.length; i++) {
    for (let c = 0; c < 3; c++) output[i * 3 + c] /= weights[i];
  }
  return output;
}
