# /// script
# requires-python = ">=3.10"
# dependencies = ["Pillow>=11,<13"]
# ///
"""Serve Style Studio with `uv run serve.py`."""

import argparse
from functools import partial
from http.server import ThreadingHTTPServer
from pathlib import Path

from model_assets import prepare_models
from multiuser import SiteHandler, Storage


def main():
    parser = argparse.ArgumentParser(description="Serve Style Studio locally.")
    parser.add_argument("--host", default="127.0.0.1", help="Bind address (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8000, help="HTTP port (default: 8000)")
    parser.add_argument("--skip-model-download", action="store_true", help="Serve immediately using cached models or browser download fallbacks")
    parser.add_argument("--download-models-only", action="store_true", help="Cache models without starting the server")
    parser.add_argument("--multiuser", action="store_true", help="Enable SQLite accounts, public gallery, image library, feeds, and profiles")
    parser.add_argument("--data-dir", type=Path, default=Path(__file__).resolve().parent / 'data', help="Directory for multiuser SQLite databases (default: ./data)")
    parser.add_argument("--secure-cookies", action="store_true", help="Require HTTPS for session cookies when hosted behind an HTTPS reverse proxy")
    args = parser.parse_args()
    directory = Path(__file__).resolve().parent
    if not args.skip_model_download:
        try:
            prepare_models(directory / "models")
        except (OSError, RuntimeError) as error:
            parser.exit(1, f"{error}\nCheck your connection and rerun uv run serve.py.\n")
    if args.download_models_only:
        return
    handler = partial(SiteHandler, directory=str(directory))
    try:
        with ThreadingHTTPServer((args.host, args.port), handler) as server:
            server.store = Storage(args.data_dir) if args.multiuser else None
            server.secure_cookies = args.secure_cookies
            print(f"Style Studio: http://{args.host}:{server.server_port}", flush=True)
            if args.multiuser:
                print(f"Multiuser mode · SQLite data: {args.data_dir.resolve()}", flush=True)
            print("Press Ctrl+C to stop.", flush=True)
            server.serve_forever()
    except KeyboardInterrupt:
        pass
    except OSError as error:
        parser.exit(1, f"Could not start the server: {error}\n")


if __name__ == "__main__":
    main()
