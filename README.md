# Style Studio

A static, browser-local neural style transfer app: upload a base photo and any style reference, generate, compare with the original, and download a PNG.

Output sizes range from 256 to 2048 pixels on the longest edge, with 1024 selected by default. The selected size preserves the photo's aspect ratio and can enlarge smaller inputs. Larger images use 512-pixel neural inference tiles with overlapping, feathered edges to bound GPU memory use. This runs style transfer across the full output, rather than stretching a small stylized result. Larger sizes take longer, and very strong textures may still show some variation between tiles. Enlarging a small source cannot restore missing photographic detail.

## Run

```sh
uv run serve.py
```

Open http://localhost:8000. Use an HTTP server rather than opening `index.html` directly: module workers and the Python source fetch require HTTP. No build step, backend, API key, or Python environment is needed by visitors. The host only serves files.

The launcher uses Python's standard library and needs no packages or virtual environment. On first launch it downloads and validates the neural models into `models/`, then serves them from localhost to avoid cross-origin model download failures. Later launches reuse the cached weights. Stop it with Ctrl+C. Choose another port with `uv run serve.py --port 8080`. It serves the app's directory even when launched from elsewhere.

Use `uv run serve.py --download-models-only` to prepare models without starting the server, or `uv run serve.py --skip-model-download` to serve immediately with browser download fallbacks. The browser tries local models first, then GitHub's raw file host and jsDelivr. The former GitHub Pages demo host redirects to another domain and is no longer used for model loading.

The first generation downloads pinned Pyodide 0.27.7, NumPy, Pillow, and TensorFlow.js 4.22.0. The roughly 12 MB of neural model weights are downloaded by the launcher from `raw.githubusercontent.com` with a `cdn.jsdelivr.net` fallback. Allow access to these hosts. The optional tutorial samples also use `storage.googleapis.com`. Runtime/model downloads depend on these third-party hosts. Uploaded image bytes stay on the device.

## Python / WebAssembly port

- `image_pipeline.py`: Pillow decoding, EXIF orientation, white background for transparency, aspect-preserving Lanczos resizing, edge padding to multiples of four, NumPy float32 NHWC normalization, style-strength blending, output cropping, validation, and PNG encoding.
- `python-worker.js`: Pyodide worker, typed-array transfers, and Python memory cleanup. Heavy Python work stays off the UI thread.
- `app.js`: file selection, drag and drop, model loading, TensorFlow.js neural inference, original comparison, progress, error recovery, and downloads.

TensorFlow/Keras has no Pyodide build. The neural part therefore uses TensorFlow.js, preferring WebGL and falling back to CPU if WebGL initialization fails. The UI explicitly describes this split. CPU mode can be slow; start with 256 px. The entire application needs only static hosting over HTTPS (or localhost).

This implements the **fast arbitrary-image stylization approach** referenced by the [TensorFlow tutorial](https://www.tensorflow.org/tutorials/generative/style_transfer), using the [MobileNet style encoder and separable transformer browser models by Reiichiro Nakano](https://github.com/reiinakano/arbitrary-image-stylization-tfjs). It does not implement the tutorial's slower iterative VGG19/Gram-matrix optimization. Unlike the source demo's embedding interpolation, the strength slider blends stylized pixels with the base in Python, so 0% reproduces the resized original exactly.

Images: JPG, PNG, WebP; at most 20 MB and 25 megapixels. The longest output side is capped at 256, 384, or 512 px; small inputs are not enlarged. Model padding is cropped before saving. Animated files use their first frame.

## Checks

The Python image pipeline can also run in CPython for verification:

```sh
uv run --with-requirements requirements-dev.txt python -m unittest discover -s tests -v
node --check app.js
node --check python-worker.js
```

Browser smoke check: load the app, click **Try an example**, then **Create my image**. Verify a visibly stylized result, working **Show original**, and a downloadable PNG. Repeat with your own portrait/transparent images; set strength to zero and verify the original. Test a second generation to exercise model reuse. Check the narrow/mobile layout and invalid-file errors. Real neural inference requires network downloads and a browser with WebGL or CPU execution available.

## Credits

- TensorFlow tutorial and Google Magenta arbitrary image stylization research.
- [Reiichiro Nakano's browser models](https://github.com/reiinakano/arbitrary-image-stylization-tfjs), distributed under Apache-2.0; model assets are downloaded at runtime, not copied into this repository.
- Tutorial sample base image: [Yellow Labrador Looking by Elf, CC BY-SA 3.0](https://commons.wikimedia.org/wiki/File:YellowLabradorLooking_new.jpg). Style sample: Wassily Kandinsky, Composition VII (1913), supplied by the TensorFlow tutorial. Sample-derived output may carry attribution/share-alike obligations; use your own images for unrestricted experiments.
