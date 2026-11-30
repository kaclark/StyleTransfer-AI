# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""Serve Style Studio with `uv run serve.py`."""

import argparse
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from model_assets import prepare_models


def main():
    parser = argparse.ArgumentParser(description="Serve Style Studio locally.")
    parser.add_argument("--host", default="127.0.0.1", help="Bind address (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8000, help="HTTP port (default: 8000)")
    parser.add_argument("--skip-model-download", action="store_true", help="Serve immediately using cached models or browser download fallbacks")
    parser.add_argument("--download-models-only", action="store_true", help="Cache models without starting the server")
    args = parser.parse_args()
    directory = Path(__file__).resolve().parent
    if not args.skip_model_download:
        try:
            prepare_models(directory / "models")
        except (OSError, RuntimeError) as error:
            parser.exit(1, f"{error}\nCheck your connection and rerun uv run serve.py.\n")
    if args.download_models_only:
        return
    handler = partial(SimpleHTTPRequestHandler, directory=str(directory))
    try:
        with ThreadingHTTPServer((args.host, args.port), handler) as server:
            print(f"Style Studio: http://{args.host}:{server.server_port}", flush=True)
            print("Press Ctrl+C to stop.", flush=True)
            server.serve_forever()
    except KeyboardInterrupt:
        pass
    except OSError as error:
        parser.exit(1, f"Could not start the server: {error}\n")


if __name__ == "__main__":
    main()
