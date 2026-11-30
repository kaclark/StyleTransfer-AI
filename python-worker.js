// Pinned runtime; Python and NumPy execute off the UI thread in WebAssembly.
import { loadPyodide } from 'https://cdn.jsdelivr.net/pyodide/v0.27.7/full/pyodide.mjs';

let runtime;
let base;
let width;
let height;
async function initialize() {
  const py = await loadPyodide();
  await py.loadPackage(['numpy', 'pillow']);
  const response = await fetch(new URL('./image_pipeline.py', import.meta.url));
  if (!response.ok) throw new Error('Could not load the Python image pipeline.');
  await py.runPythonAsync(await response.text());
  return py;
}

function toTypedArray(proxy) {
  const view = proxy.getBuffer();
  try { return new Float32Array(view.data); }
  finally { view.release(); }
}

self.onmessage = async ({ data: { id, method, ...data } }) => {
  const proxies = [];
  try {
    if (!runtime) runtime = initialize().catch(error => { runtime = null; throw error; });
    const py = await runtime;
    if (method === 'init') {
      self.postMessage({ id, result: true });
      return;
    }
    let result;
    if (method === 'prepare') {
      py.globals.set('base_bytes', data.base);
      py.globals.set('style_bytes', data.style);
      py.globals.set('output_size', data.size);
      try {
        py.runPython(`
base_pixels, output_width, output_height = prepare_image(base_bytes.to_py(), output_size, upscale=True)
style_pixels, _, _ = prepare_image(style_bytes.to_py(), 256, pad=False)
`);
      } finally {
        py.globals.delete('base_bytes');
        py.globals.delete('style_bytes');
      }
      const baseProxy = py.globals.get('base_pixels');
      const styleProxy = py.globals.get('style_pixels');
      proxies.push(baseProxy, styleProxy);
      width = py.globals.get('output_width');
      height = py.globals.get('output_height');
      const baseShapeProxy = baseProxy.shape;
      const styleShapeProxy = styleProxy.shape;
      proxies.push(baseShapeProxy, styleShapeProxy);
      const baseShape = baseShapeProxy.toJs();
      const styleShape = styleShapeProxy.toJs();
      // Preserve the normalized original in Python for blending/export.
      base = true;
      result = { base: toTypedArray(baseProxy), style: toTypedArray(styleProxy), baseShape, styleShape, width, height };
      self.postMessage({ id, result }, [result.base.buffer, result.style.buffer]);
      return;
    }
    if (method === 'export') {
      if (!base) throw new Error('Prepare the source image first.');
      py.globals.set('model_pixels', data.pixels);
      py.globals.set('blend_strength', data.strength);
      try {
        const bytes = py.runPython('export_image(model_pixels.to_py(), base_pixels, output_width, output_height, blend_strength)');
        proxies.push(bytes);
        result = bytes.toJs();
      } finally { py.globals.delete('model_pixels'); }
      self.postMessage({ id, result }, [result.buffer]);
      return;
    }
    throw new Error(`Unknown Python operation: ${method}`);
  } catch (error) {
    self.postMessage({ id, error: error.message || String(error) });
  } finally {
    for (const proxy of proxies) proxy.destroy();
  }
};
