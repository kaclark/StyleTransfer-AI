import { loadModel } from './model-loader.js';
import { renderTiled } from './tiled-render.js';

const $ = id => document.getElementById(id);
const sources = { base: null, style: null };
let busy = false;
let worker;
let workerReady;
let nextId = 0;
let models;
let modelsLoading;
let resultURL;
let originalURL;
const pending = new Map();

function showScreen(screen, focus = true) {
  document.dispatchEvent(new CustomEvent('studio:show'));
  const showingResult = screen === 'result' && Boolean(resultURL);
  $('input-screen').hidden = showingResult;
  $('result-screen').hidden = !showingResult;
  $('input-step').toggleAttribute('aria-current', !showingResult);
  $('result-step').toggleAttribute('aria-current', showingResult);
  (showingResult ? $('result-step') : $('input-step')).setAttribute('aria-current', 'step');
  if (focus) {
    $(showingResult ? 'result-heading' : 'input-heading').focus({ preventScroll: true });
    window.scrollTo({ top: 0, behavior: 'instant' });
  }
}

$('input-step').addEventListener('click', () => showScreen('input'));
$('edit-inputs').addEventListener('click', () => showScreen('input'));
$('result-step').addEventListener('click', () => showScreen('result'));

function status(message, progress, error = false) {
  $('status-wrap').hidden = !message;
  $('status').textContent = message;
  $('status').classList.toggle('error', error);
  $('progress').hidden = progress == null;
  if (progress != null) $('progress').value = progress;
}

function updateControls() {
  $('generate').disabled = busy || !sources.base || !sources.style;
  $('examples').disabled = busy;
  for (const id of ['base-file', 'style-file', 'strength', 'size']) $(id).disabled = busy;
  $('compare').disabled = busy || !resultURL;
  $('input-step').disabled = busy;
  $('result-step').disabled = busy || !resultURL;
  document.body.classList.toggle('busy', busy);
  $('canvas-area').setAttribute('aria-busy', String(busy));
  document.dispatchEvent(new CustomEvent('studio:busy', { detail: busy }));
}

function clearResult() {
  document.dispatchEvent(new CustomEvent('studio:clear'));
  if (resultURL) URL.revokeObjectURL(resultURL);
  if (originalURL) URL.revokeObjectURL(originalURL);
  resultURL = originalURL = null;
  $('result').hidden = true;
  $('result').removeAttribute('src');
  $('empty-result').hidden = false;
  $('download').removeAttribute('href');
  $('download').classList.add('disabled');
  $('download').setAttribute('aria-disabled', 'true');
  $('compare').checked = false;
  $('result-meta').textContent = 'THE CANVAS';
  showScreen('input', false);
  updateControls();
}

export async function setSource(kind, file) {
  if (busy || !file) return;
  if (!['image/jpeg', 'image/png', 'image/webp'].includes(file.type)) throw new Error('Choose a JPG, PNG, or WebP image.');
  if (file.size > 20 * 1024 * 1024 || file.size === 0) throw new Error('Choose a nonempty image smaller than 20 MB.');
  const url = URL.createObjectURL(file);
  const image = new Image();
  try {
    image.src = url;
    await image.decode();
    if (image.naturalWidth * image.naturalHeight > 25_000_000) throw new Error('Use an image under 25 megapixels.');
    if (busy) { URL.revokeObjectURL(url); return; }
    if (sources[kind]) URL.revokeObjectURL(sources[kind].url);
    sources[kind] = { file, url, image };
    document.dispatchEvent(new CustomEvent('studio:source', { detail: { kind, file, url } }));
    const preview = $(`${kind}-preview`);
    preview.src = url;
    preview.hidden = false;
    $(`${kind}-zone`).querySelector('.upload-prompt').hidden = true;
    $(`${kind}-zone`).querySelector('.replace').hidden = false;
    $(`${kind}-name`).textContent = file.name;
    clearResult();
    status(sources.base && sources.style ? 'Ready to make something new.' : 'Add the other image to continue.');
  } catch (error) {
    URL.revokeObjectURL(url);
    throw new Error(error.message || 'This image could not be decoded. Try another file.');
  }
}

for (const kind of ['base', 'style']) {
  $(`${kind}-file`).addEventListener('change', async event => {
    try { await setSource(kind, event.target.files[0]); }
    catch (error) { status(error.message, null, true); }
    finally { event.target.value = ''; }
  });
  const zone = $(`${kind}-zone`);
  for (const eventName of ['dragenter', 'dragover']) zone.addEventListener(eventName, event => {
    event.preventDefault();
    if (!busy) zone.classList.add('dragover');
  });
  for (const eventName of ['dragleave', 'drop']) zone.addEventListener(eventName, event => {
    event.preventDefault(); zone.classList.remove('dragover');
  });
  zone.addEventListener('drop', async event => {
    try { await setSource(kind, event.dataTransfer.files[0]); }
    catch (error) { status(error.message, null, true); }
  });
}

$('strength').addEventListener('input', () => {
  $('strength-value').textContent = `${$('strength').value}%`;
  if (resultURL) clearResult();
});
$('size').addEventListener('change', clearResult);
$('compare').addEventListener('change', () => {
  $('result').src = $('compare').checked ? originalURL : resultURL;
});

$('examples').addEventListener('click', async () => {
  $('examples').disabled = true;
  status('Loading the tutorial’s sample images…');
  try {
    const urls = [
      ['base', 'YellowLabradorLooking_new.jpg', 'Labrador.jpg'],
      ['style', 'Vassily_Kandinsky%2C_1913_-_Composition_7.jpg', 'Kandinsky.jpg'],
    ];
    const files = await Promise.all(urls.map(async ([kind, path, name]) => {
      const response = await fetch(`https://storage.googleapis.com/download.tensorflow.org/example_images/${path}`);
      if (!response.ok) throw new Error('Could not load the examples. Please upload your own images.');
      return [kind, new File([await response.blob()], name, { type: 'image/jpeg' })];
    }));
    for (const [kind, file] of files) await setSource(kind, file);
  } catch (error) { status(error.message, null, true); }
  finally { updateControls(); }
});

function callPython(method, data = {}, transfer = []) {
  const id = ++nextId;
  return new Promise((resolve, reject) => {
    pending.set(id, { resolve, reject });
    worker.postMessage({ id, method, ...data }, transfer);
  });
}

async function initPython() {
  if (!worker) {
    worker = new Worker(new URL('./python-worker.js', import.meta.url), { type: 'module' });
    worker.onmessage = ({ data }) => {
      const task = pending.get(data.id);
      if (!task) return;
      pending.delete(data.id);
      if (data.error) task.reject(new Error(data.error)); else task.resolve(data.result);
    };
    worker.onerror = event => {
      event.preventDefault();
      for (const task of pending.values()) task.reject(new Error('Python could not start. Check your connection to cdn.jsdelivr.net, then try again.'));
      pending.clear();
      worker.terminate();
      worker = workerReady = null;
    };
  }
  if (!workerReady) workerReady = callPython('init').catch(error => { workerReady = null; throw error; });
  return workerReady;
}

async function loadTensorFlow() {
  if (window.tf) return window.tf;
  await new Promise((resolve, reject) => {
    const script = document.createElement('script');
    script.src = 'https://cdn.jsdelivr.net/npm/@tensorflow/tfjs@4.22.0/dist/tf.min.js';
    script.onload = resolve;
    script.onerror = () => { script.remove(); reject(new Error('Could not download TensorFlow.js. Check your internet connection and retry.')); };
    document.head.append(script);
  });
  return window.tf;
}

async function loadModels() {
  if (models) return models;
  if (!modelsLoading) modelsLoading = initializeModels().finally(() => { modelsLoading = null; });
  return modelsLoading;
}

async function initializeModels() {
  const tf = await loadTensorFlow();
  try { await tf.setBackend('webgl'); await tf.ready(); }
  catch { await tf.setBackend('cpu'); await tf.ready(); }
  const loaded = [];
  try {
    // Sequential downloads allow a failed load to clean up every completed model.
    loaded.push(await loadModel(tf, 'saved_model_style_js'));
    loaded.push(await loadModel(tf, 'saved_model_transformer_separable_js'));
    models = { tf, style: loaded[0], transform: loaded[1] };
    return models;
  } catch (error) {
    loaded.forEach(model => model.dispose());
    throw error;
  }
}

async function originalPreview(image, width, height) {
  // Browser decoding honors EXIF orientation, matching the Python preparation.
  const canvas = document.createElement('canvas');
  canvas.width = width; canvas.height = height;
  const context = canvas.getContext('2d');
  context.fillStyle = 'white'; context.fillRect(0, 0, width, height);
  context.drawImage(image, 0, 0, width, height);
  const blob = await new Promise(resolve => canvas.toBlob(resolve, 'image/png'));
  if (!blob) throw new Error('Could not create original preview.');
  return URL.createObjectURL(blob);
}

async function imageForPython(image, maxDimension) {
  // Reuse the successfully decoded source image and re-encode it so
  // Pyodide's Pillow sees the same pixels even when its format plugins differ.
  const scale = Math.min(1, maxDimension / Math.max(image.naturalWidth, image.naturalHeight));
  const canvas = document.createElement('canvas');
  canvas.width = Math.max(1, Math.round(image.naturalWidth * scale));
  canvas.height = Math.max(1, Math.round(image.naturalHeight * scale));
  canvas.getContext('2d').drawImage(image, 0, 0, canvas.width, canvas.height);
  const blob = await new Promise(resolve => canvas.toBlob(resolve, 'image/png'));
  if (!blob) throw new Error('Could not prepare this image. Try another file.');
  return new Uint8Array(await blob.arrayBuffer());
}

$('generate').addEventListener('click', async () => {
  if (busy || !sources.base || !sources.style) return;
  busy = true;
  clearResult();
  updateControls();
  $('generate').textContent = 'Creating your image…';
  const start = performance.now();
  const tensors = [];
  try {
    status('Preparing your images…', 5);
    const outputSize = Number($('size').value);
    const [baseBytes, styleBytes] = await Promise.all([
      imageForPython(sources.base.image, outputSize),
      imageForPython(sources.style.image, 256),
    ]);
    status('Loading Python and neural models. The first run can take a minute…', 8);
    const [, network] = await Promise.all([initPython(), loadModels()]);
    const { tf, style, transform } = network;
    status('Python: preparing your images…', 30);
    const prepared = await callPython('prepare', {
      base: baseBytes, style: styleBytes, size: outputSize,
    }, [baseBytes.buffer, styleBytes.buffer]);
    status('Learning the colors and textures of your style…', 50);
    await tf.nextFrame();
    const reference = tf.tensor(prepared.style, prepared.styleShape);
    tensors.push(reference);
    const embedding = await style.executeAsync(reference);
    tensors.push(embedding);
    status(`Painting your photo${tf.getBackend() === 'cpu' ? ' (CPU mode may take longer)' : ''}…`, 68);
    await tf.nextFrame();
    const pixels = await renderTiled(prepared.base, prepared.baseShape, async (tile, shape) => {
      const input = tf.tensor(tile, shape);
      let output;
      try {
        output = await transform.executeAsync([input, embedding]);
        return await output.data();
      } finally {
        input.dispose();
        if (output) tf.dispose(output);
      }
    }, (completed, total) => {
      status(`Painting your photo · section ${completed} of ${total}${tf.getBackend() === 'cpu' ? ' · CPU' : ''}…`, 55 + 35 * completed / total);
    });
    prepared.base = prepared.style = null;
    status('Python: blending your image and exporting PNG…', 92);
    const png = await callPython('export', { pixels, strength: Number($('strength').value) / 100 }, [pixels.buffer]);
    originalURL = await originalPreview(sources.base.image, prepared.width, prepared.height);
    resultURL = URL.createObjectURL(new Blob([png], { type: 'image/png' }));
    document.dispatchEvent(new CustomEvent('studio:result', { detail: { blob: new Blob([png], { type: 'image/png' }), width: prepared.width, height: prepared.height } }));
    $('result').src = resultURL;
    $('result').hidden = false;
    $('empty-result').hidden = true;
    $('download').href = resultURL;
    $('download').download = `style-studio-${Date.now()}.png`;
    $('download').classList.remove('disabled');
    $('download').setAttribute('aria-disabled', 'false');
    $('result-meta').textContent = `${prepared.width} × ${prepared.height} PX`;
    status(`Ready in ${((performance.now() - start) / 1000).toFixed(1)} seconds · ${tf.getBackend() === 'webgl' ? 'GPU' : 'CPU'} · processed on your device.`);
    showScreen('result');
  } catch (error) {
    console.error(error);
    status(error.message || 'Something went wrong. Try a smaller image and retry.', null, true);
  } finally {
    // A render/export error must not leak GPU tensors between attempts.
    tensors.forEach(tensor => tfDispose(tensor));
    busy = false;
    $('generate').textContent = 'Create my image';
    updateControls();
  }
});

function tfDispose(value) { window.tf?.dispose(value); }
