"""Download public model assets for same-origin browser loading (stdlib only)."""
import json
import math
from pathlib import Path, PurePosixPath
from urllib.error import URLError
from urllib.request import Request, urlopen

MODEL_NAMES = ("saved_model_style_js", "saved_model_transformer_separable_js")
MODEL_ORIGINS = (
    "https://raw.githubusercontent.com/reiinakano/arbitrary-image-stylization-tfjs/master/",
    "https://cdn.jsdelivr.net/gh/reiinakano/arbitrary-image-stylization-tfjs@master/",
)


def download(relative_path):
    errors = []
    for origin in MODEL_ORIGINS:
        url = origin + relative_path
        try:
            request = Request(url, headers={"User-Agent": "StyleStudio/1.0"})
            with urlopen(request, timeout=45) as response:
                data = response.read()
            if not data or data.lstrip().lower().startswith((b"<!doctype", b"<html")):
                raise ValueError("Received an empty file or HTML instead of model data")
            return data
        except (OSError, URLError, ValueError) as error:
            errors.append(f"{url}: {error}")
    raise RuntimeError("Model download failed:\n" + "\n".join(errors))


def write_atomic(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".part")
    try:
        temporary.write_bytes(data)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def shard_path(root, value):
    path = PurePosixPath(value)
    if not value or path.is_absolute() or ".." in path.parts or "\\" in value or ":" in value:
        raise ValueError(f"Invalid model weight path: {value}")
    return root.joinpath(*path.parts)


def weight_bytes(weights):
    sizes = {"float32": 4, "int32": 4, "bool": 1, "complex64": 8, "uint8": 1, "uint16": 2}
    return sum(math.prod(weight["shape"]) * sizes[weight.get("quantization", {}).get("dtype", weight["dtype"])] for weight in weights)


def prepare_models(directory):
    """Cache manifests and shards; validate byte counts before exposing manifests."""
    for name in MODEL_NAMES:
        root = Path(directory) / name
        manifest_path = root / "model.json"
        data = manifest_path.read_bytes() if manifest_path.exists() else download(f"{name}/model.json")
        try:
            manifest = json.loads(data)
            if not manifest.get("modelTopology") or not manifest.get("weightsManifest"):
                raise ValueError("Missing graph or weights")
            for group in manifest["weightsManifest"]:
                paths = [(value, shard_path(root, value)) for value in group["paths"]]
                expected = weight_bytes(group["weights"])
                if not paths or any(not path.is_file() for _, path in paths) or sum(path.stat().st_size for _, path in paths) != expected:
                    print(f"Downloading {name} weights…", flush=True)
                    for value, path in paths:
                        write_atomic(path, download(f"{name}/{value}"))
                if sum(path.stat().st_size for _, path in paths) != expected:
                    raise ValueError(f"Incomplete model weights for {name}; retry the download")
        except (ValueError, KeyError, TypeError) as error:
            manifest_path.unlink(missing_ok=True)
            raise RuntimeError(f"Invalid model {name}: {error}") from error
        write_atomic(manifest_path, data)
        print(f"Model ready: {name}", flush=True)
