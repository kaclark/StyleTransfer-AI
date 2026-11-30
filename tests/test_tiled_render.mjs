import { test } from 'node:test';
import assert from 'node:assert/strict';
import { renderTiled } from '../tiled-render.js';

for (const [height, width] of [[32, 32], [384, 512], [580, 1028], [32, 2048]]) {
  test(`tiled reconstruction preserves every pixel of ${width} × ${height}`, async () => {
    const source = Float32Array.from({ length: height * width * 3 }, (_, i) => (i % 251) / 250);
    const progress = [];
    let calls = 0;
    const output = await renderTiled(source, [1, height, width, 3], async (tile, shape) => {
      calls++;
      assert.ok(shape[1] <= 512 && shape[2] <= 512);
      assert.equal(shape[1] % 4, 0);
      assert.equal(shape[2] % 4, 0);
      assert.equal(tile.length, shape[1] * shape[2] * 3);
      return tile;
    }, (done, total) => progress.push([done, total]));
    assert.equal(output.length, source.length);
    for (let i = 0; i < source.length; i++) {
      assert.ok(Math.abs(output[i] - source[i]) < 1e-6, `Pixel ${i} changed`);
    }
    assert.deepEqual(progress.at(-1), [calls, calls]);
  });
}

test('bad dimensions and failed rendering are reported', async () => {
  await assert.rejects(renderTiled(new Float32Array(3), [1, 1, 1, 3], tile => tile), /Invalid image dimensions/);
  await assert.rejects(renderTiled(new Float32Array(32 * 32 * 3), [1, 32, 32, 3], async () => {
    throw new Error('GPU unavailable');
  }), /GPU unavailable/);
  await assert.rejects(renderTiled(new Float32Array(32 * 32 * 3), [1, 32, 32, 3], async () => new Float32Array(3)), /Unexpected model output size/);
});
