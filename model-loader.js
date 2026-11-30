// Browser fallbacks also support ordinary static hosting without the uv launcher.
export const MODEL_ROOTS = [
  new URL('./models/', import.meta.url).href,
  'https://raw.githubusercontent.com/reiinakano/arbitrary-image-stylization-tfjs/master/',
  'https://cdn.jsdelivr.net/gh/reiinakano/arbitrary-image-stylization-tfjs@master/',
];

export async function loadModel(tf, name, roots = MODEL_ROOTS) {
  const errors = [];
  for (const root of roots) {
    const url = `${root}${name}/model.json`;
    try {
      return await tf.loadGraphModel(url, { requestInit: { cache: 'no-cache' } });
    } catch (error) {
      errors.push(`${url}: ${error.message || error}`);
    }
  }
  throw new Error(`Could not load ${name}. Restart with "uv run serve.py" to download local models. Download errors: ${errors.join(' | ')}`);
}
