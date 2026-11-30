# Style Studio

A browser-local neural style transfer app with an optional SQLite community server: upload a base photo and any style reference, generate, compare with the original, and download a PNG.

Output sizes range from 256 to 2048 pixels on the longest edge, with 1024 selected by default. The selected size preserves the photo's aspect ratio and can enlarge smaller inputs. Larger images use 512-pixel neural inference tiles with overlapping, feathered edges to bound GPU memory use. This runs style transfer across the full output, rather than stretching a small stylized result. Larger sizes take longer, and very strong textures may still show some variation between tiles. Enlarging a small source cannot restore missing photographic detail.

## Run

### Docker Compose

```sh
docker compose up --build -d
```

Open http://localhost:7272. Compose enables multiuser mode and keeps downloaded models and SQLite databases in named `models` and `data` volumes. The first start downloads the neural models; follow progress with `docker compose logs -f app`. The browser still downloads Pyodide and TensorFlow.js on first use.

The port is bound to localhost by default. To serve other devices, change the port mapping in `compose.yml` to `7272:8000`. For an HTTPS reverse proxy, also add `--secure-cookies` to the Dockerfile command or override the service command in Compose. Stop the app with `docker compose down`; this preserves both volumes.

### Install as an app

Style Studio can be installed from your browser's app/install menu on localhost or an HTTPS host. Its interface works offline after the first successful visit. Neural generation can also work offline after a successful online generation has cached the browser runtimes and model files, subject to available browser storage. The public gallery, accounts, and image library still require the server. Uploaded images and generated results are never stored in the service worker cache.

### Local Python

```sh
uv run serve.py
```

Open http://localhost:8000. Use an HTTP server rather than opening `index.html` directly: module workers and the Python source fetch require HTTP. No build step, backend, API key, or Python environment is needed by visitors. The host only serves files.

uv manages the launcher's Pillow dependency automatically; no manual virtual environment setup is needed. On first launch it downloads and validates the neural models into `models/`, then serves them from localhost to avoid cross-origin model download failures. Later launches reuse the cached weights. Stop it with Ctrl+C. Choose another port with `uv run serve.py --port 8080`. It serves the app's directory even when launched from elsewhere.

Use `uv run serve.py --download-models-only` to prepare models without starting the server, or `uv run serve.py --skip-model-download` to serve immediately with browser download fallbacks. The browser tries local models first, then GitHub's raw file host and jsDelivr. The former GitHub Pages demo host redirects to another domain and is no longer used for model loading.

The first generation downloads pinned Pyodide 0.27.7, NumPy, Pillow, and TensorFlow.js 4.22.0. The roughly 12 MB of neural model weights are downloaded by the launcher from `raw.githubusercontent.com` with a `cdn.jsdelivr.net` fallback. Allow access to these hosts. The optional tutorial samples also use `storage.googleapis.com`. Runtime/model downloads depend on these third-party hosts. Image processing stays on the device; in multiuser mode only explicitly published results, donated images, and profile pictures are sent to the server.

## Multiuser mode

```sh
uv run serve.py --multiuser
```

This enables sign-up/login, a public gallery, a shared image library, personal feeds, and editable public profiles. The default mode does not create databases or expose account APIs. Generating and downloading images never requires an account.

- **Accounts:** unique usernames (3–24 letters, numbers, or underscores), passwords (10–128 characters), display names, bios, and optional profile pictures. Passwords use salted scrypt hashes. Seven-day sessions use hashed random tokens in SQLite and HttpOnly, SameSite cookies. Logging out invalidates the session. Login and sign-up attempts are rate limited.
- **Public gallery:** after generation, log in and explicitly check the sharing box before publishing. The server receives the result only. Posts appear in the public gallery and on the author's profile. Owners can remove their posts.
- **Donated images:** log in, add a base or style image, choose **Donate image**, and confirm public reuse. The image library has base/style lists and lets anyone select an image for either input. Owners can remove their donations. Sharing a result never implicitly donates either source image.
- **Feeds:** **My feed** aggregates the signed-in user's public posts and public posts from followed accounts, newest first. Follow/unfollow accounts from their public profile. Gallery, library, and feed lists paginate in batches of 24.
- **Profiles:** profile links use `#profile/username`. Edit your display name, bio, and profile picture from **My profile**. Profile pictures are cropped to 256 × 256 PNGs. Other users can view the bio and public posts, but cannot edit the profile.

SQLite files are created in `data/` by default, with the schemas in [schema.sql](schema.sql) and [library-schema.sql](library-schema.sql):

| Database | Tables | Image storage |
| --- | --- | --- |
| `community.sqlite3` | `users`, `sessions`, `gallery_entries`, `follows` | Profile pictures and gallery PNG BLOBs |
| `image-library.sqlite3` | `donated_images` | Donated base/style PNG BLOBs, with owner, role, title, dimensions, and timestamp |

Change the location with `--data-dir /path/to/data`. Both databases and their WAL files are excluded from Git and cannot be downloaded through the static server. Back up both databases together (stop the server first or use SQLite's online backup API). The databases have schema version 1; creation is idempotent on restart.

To make the server reachable on your network:

```sh
uv run serve.py --multiuser --host 0.0.0.0 --port 8000
```

For an internet-facing installation, put it behind an HTTPS reverse proxy and enable `--secure-cookies`. Preserve the public `Host` header; write requests require a matching `Origin`. This is a small self-hosted community server, without email verification, password recovery, or moderation/admin tooling.

## Python / WebAssembly port

- `image_pipeline.py`: Pillow decoding, EXIF orientation, white background for transparency, aspect-preserving Lanczos resizing, edge padding to multiples of four, NumPy float32 NHWC normalization, style-strength blending, output cropping, validation, and PNG encoding.
- `python-worker.js`: Pyodide worker, typed-array transfers, and Python memory cleanup. Heavy Python work stays off the UI thread.
- `app.js`: file selection, drag and drop, model loading, TensorFlow.js neural inference, original comparison, progress, error recovery, and downloads.

TensorFlow/Keras has no Pyodide build. The neural part therefore uses TensorFlow.js, preferring WebGL and falling back to CPU if WebGL initialization fails. CPU mode can be slow; start with 256 px. Browser-only mode can use static hosting over HTTPS (or localhost); community features require the Python server with `--multiuser`.

This implements the **fast arbitrary-image stylization approach** referenced by the [TensorFlow tutorial](https://www.tensorflow.org/tutorials/generative/style_transfer), using the [MobileNet style encoder and separable transformer browser models by Reiichiro Nakano](https://github.com/reiinakano/arbitrary-image-stylization-tfjs). It does not implement the tutorial's slower iterative VGG19/Gram-matrix optimization. Unlike the source demo's embedding interpolation, the strength slider blends stylized pixels with the base in Python, so 0% reproduces the resized original exactly.

Images: JPG, PNG, WebP; at most 20 MB and 25 megapixels. The longest output side is 256, 384, 512, 1024, or 2048 px. Model padding is cropped before saving. Animated files use their first frame. Public uploads are decoded and re-encoded as PNG to remove metadata; only PNG responses are served for public images.

## Checks

The Python image pipeline can also run in CPython for verification:

```sh
uv run --with-requirements requirements-dev.txt python -m unittest discover -s tests -v
node --check app.js
node --check python-worker.js
node --check community.js
node --test tests/test_model_loader.mjs tests/test_tiled_render.mjs
```

Browser smoke check: load the app, click **Try an example**, then **Create my image**. Verify a visibly stylized result, working **Show original**, and a downloadable PNG. Repeat with your own portrait/transparent images; set strength to zero and verify the original. Test a second generation to exercise model reuse. Check the narrow/mobile layout and invalid-file errors. Real neural inference requires network downloads and a browser with WebGL or CPU execution available.

### Python Playwright UI suite

The UI suite runs entirely through uv, pytest, and Python Playwright. It starts its own temporary server and SQLite databases, without using your account data. No npm setup is needed.

```sh
# First run: install Chromium, then test the UI and actual neural generation.
uv run tests/ui.py --install-browser --neural

# Later runs, using the installed browser:
uv run tests/ui.py --neural

# Faster UI-only checks, without neural downloads:
uv run tests/ui.py
```

The checks cover desktop, tablet, and mobile layouts in both themes, centered login/sign-up actions, keyboard focus and dismissal, password visibility, validation and error recovery, accounts and persistent sessions, uploads and settings, donation consent and reuse, gallery publishing/removal, profiles/avatars, and follow feeds. `--neural` additionally runs the real model, Pyodide export, original comparison, download, and opt-in publishing flow. Screenshots are saved in `test-results/ui/`; use `--artifacts /path/to/output` to change the destination. Use `--headed` to watch the browser, or pass pytest options such as `-k auth` to select tests.

## Credits

- TensorFlow tutorial and Google Magenta arbitrary image stylization research.
- [Reiichiro Nakano's browser models](https://github.com/reiinakano/arbitrary-image-stylization-tfjs), distributed under Apache-2.0; model assets are downloaded at runtime, not copied into this repository.
- Tutorial sample base image: [Yellow Labrador Looking by Elf, CC BY-SA 3.0](https://commons.wikimedia.org/wiki/File:YellowLabradorLooking_new.jpg). Style sample: Wassily Kandinsky, Composition VII (1913), supplied by the TensorFlow tutorial. Sample-derived output may carry attribution/share-alike obligations; use your own images for unrestricted experiments.
