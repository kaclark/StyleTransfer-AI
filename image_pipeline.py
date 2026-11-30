"""Image preparation/export shared by Pyodide and ordinary CPython tests.

Neural inference is deliberately a JS boundary: TensorFlow has no Pyodide wheel.
"""
from io import BytesIO

import numpy as np
from PIL import Image, ImageOps

MAX_UPLOAD_BYTES = 20 * 1024 * 1024
Image.MAX_IMAGE_PIXELS = 25_000_000


def prepare_image(data, max_dimension=384, pad=True, upscale=False):
    """Decode, orient, flatten transparency, resize and normalize to NHWC float32."""
    if not data or len(data) > MAX_UPLOAD_BYTES:
        raise ValueError("Choose a nonempty image smaller than 20 MB.")
    if max_dimension not in (256, 384, 512, 1024, 2048):
        raise ValueError("Unsupported output size.")
    with Image.open(BytesIO(bytes(data))) as source:
        if source.format not in ("JPEG", "PNG", "WEBP"):
            raise ValueError("Please choose a JPG, PNG, or WebP image.")
        if source.width * source.height > Image.MAX_IMAGE_PIXELS:
            raise ValueError("Image is too large to decode. Use an image under 25 megapixels.")
        oriented = ImageOps.exif_transpose(source).convert("RGBA")
        image = Image.new("RGBA", oriented.size, "white")
        image.alpha_composite(oriented)
        image = image.convert("RGB")
    scale = max_dimension / max(image.size)
    if not upscale:
        scale = min(1.0, scale)
    width, height = [max(1, round(d * scale)) for d in image.size]
    image = image.resize((width, height), Image.Resampling.LANCZOS)
    pixels = np.asarray(image, dtype=np.float32) / 255.0
    # Tiny/narrow uploads need enough spatial extent for the convolutional nets.
    # Transformer downsamples twice. Edge padding preserves the source aspect ratio.
    padded_height = max(32, height + ((-height) % 4 if pad else 0))
    padded_width = max(32, width + ((-width) % 4 if pad else 0))
    pixels = np.pad(pixels, ((0, padded_height - height), (0, padded_width - width), (0, 0)), mode="edge")
    return np.ascontiguousarray(pixels[None]), width, height


def export_image(stylized, base, width, height, strength):
    """Blend the model output with the photo, remove padding and encode a PNG."""
    if not 0 <= strength <= 1:
        raise ValueError("Style strength must be between 0 and 1.")
    stylized = np.asarray(stylized, dtype=np.float32).reshape(base.shape)
    if not np.isfinite(stylized).all():
        raise ValueError("The model produced invalid pixels. Try a smaller output size.")
    pixels = base * (1.0 - strength) + stylized * strength
    pixels = np.rint(np.clip(pixels[0, :height, :width], 0, 1) * 255).astype(np.uint8)
    output = BytesIO()
    Image.fromarray(pixels).save(output, format="PNG")
    return output.getvalue()
