"""Pillow-based Petpet animated GIF renderer with clean transparency handling."""
from io import BytesIO
from pathlib import Path
from typing import Dict, List, Tuple

from PIL import Image, ImageDraw, ImageOps

from .settings import GifParams, hex_to_rgb

# Canonical 5-frame Petpet target layout in 112x112 reference coordinates:
# (x, y, width, height) matching classic benisland / toolwa petpet motion.
CANONICAL_SIZE = 112.0
BASE_LOCS: Tuple[Tuple[float, float, float, float], ...] = (
    (14.0, 20.0, 98.0, 98.0),
    (12.0, 33.0, 101.0, 85.0),
    (8.0, 40.0, 110.0, 76.0),
    (10.0, 33.0, 102.0, 84.0),
    (12.0, 20.0, 98.0, 98.0),
)

ASSETS_HAND_DIR = Path(__file__).resolve().parent / "assets" / "hand"
FRAME_COUNT = len(BASE_LOCS)
_HAND_CACHE: Dict[int, Image.Image] = {}


class RenderError(Exception):
    """Raised when input image decoding or GIF rendering fails."""


def clear_asset_cache() -> None:
    """Release cached hand sprite PIL images on plugin termination."""
    _HAND_CACHE.clear()


def _load_hand_sprites() -> List[Image.Image]:
    sprites: List[Image.Image] = []
    for idx in range(FRAME_COUNT):
        img = _HAND_CACHE.get(idx)
        if img is None:
            path = ASSETS_HAND_DIR / f"hand_{idx}.png"
            if not path.is_file():
                raise RenderError(f"缺少手掌素材文件：{path.name}")
            with Image.open(path) as opened:
                img = opened.convert("RGBA")
            _HAND_CACHE[idx] = img
        sprites.append(img)
    return sprites


def _prepare_target_image(image_bytes: bytes, params: GifParams) -> Image.Image:
    if not image_bytes:
        raise RenderError("目标图片数据为空。")
    try:
        with Image.open(BytesIO(image_bytes)) as opened:
            # Handle multi-frame animated inputs cleanly by taking the first frame
            if getattr(opened, "is_animated", False):
                opened.seek(0)
            transposed = ImageOps.exif_transpose(opened)
            rgba = transposed.convert("RGBA")
    except Exception as exc:
        raise RenderError(f"无法解析目标图片：{exc}") from exc

    # Normalize to crisp high-res square before per-frame squishing
    work_size = max(256, params.resolution * 2)
    square = ImageOps.fit(
        rgba,
        (work_size, work_size),
        method=Image.Resampling.LANCZOS,
        centering=(0.5, 0.5),
    )

    if params.flip:
        square = ImageOps.mirror(square)

    if params.circle_crop:
        # 2x supersampled circular mask for smooth anti-aliased edge
        mask_hi = Image.new("L", (work_size * 2, work_size * 2), 0)
        ImageDraw.Draw(mask_hi).ellipse(
            (0, 0, work_size * 2 - 1, work_size * 2 - 1),
            fill=255,
        )
        mask = mask_hi.resize((work_size, work_size), Image.Resampling.LANCZOS)
        # Preserve original transparency inside circle
        orig_alpha = square.getchannel("A")
        combined = Image.new("L", (work_size, work_size), 0)
        combined.paste(orig_alpha, (0, 0), mask)
        square.putalpha(combined)

    return square


def _compute_frame_box(frame_idx: int, params: GifParams) -> Tuple[int, int, int, int]:
    """Compute target (x, y, width, height) in output pixels for frame_idx."""
    x0, y0, w0, h0 = BASE_LOCS[0]
    bx, by, bw, bh = BASE_LOCS[frame_idx]

    # Scale deformation delta relative to frame 0 by squish factor
    squish = params.squish
    w_c = max(20.0, w0 + (bw - w0) * squish)
    h_c = max(20.0, h0 + (bh - h0) * squish)
    x_c = x0 + (bx - x0) * squish
    y_c = y0 + (by - y0) * squish

    # Mirror target horizontal layout when using flipped (right-side) hand
    if params.flip_hand:
        x_c = CANONICAL_SIZE - (x_c + w_c)

    # Scale around bottom-center anchor so target stays grounded while petting
    cx = x_c + w_c / 2.0
    bottom = y_c + h_c
    w_s = max(12.0, w_c * params.scale)
    h_s = max(12.0, h_c * params.scale)
    x_s = cx - w_s / 2.0 + float(params.offset_x)
    y_s = bottom - h_s + float(params.offset_y)

    k = params.resolution / CANONICAL_SIZE
    out_w = max(8, int(round(w_s * k)))
    out_h = max(8, int(round(h_s * k)))
    out_x = int(round(x_s * k))
    out_y = int(round(y_s * k))
    return out_x, out_y, out_w, out_h


def _safe_alpha_composite(canvas: Image.Image, fg: Image.Image, pos: Tuple[int, int]) -> None:
    """Safely alpha-composite fg onto canvas even if pos is negative or partially out of bounds."""
    x, y = pos
    cw, ch = canvas.size
    fw, fh = fg.size

    src_x0 = max(0, -x)
    src_y0 = max(0, -y)
    dst_x0 = max(0, x)
    dst_y0 = max(0, y)
    vis_w = min(fw - src_x0, cw - dst_x0)
    vis_h = min(fh - src_y0, ch - dst_y0)
    if vis_w <= 0 or vis_h <= 0:
        return

    crop = fg.crop((src_x0, src_y0, src_x0 + vis_w, src_y0 + vis_h))
    canvas.alpha_composite(crop, dest=(dst_x0, dst_y0))


def _quantize_transparent_frame(frame: Image.Image) -> Image.Image:
    """Quantize an RGBA frame to 255 colors + index 255 strictly reserved for transparency."""
    alpha = frame.getchannel("A")
    # Crisp 1-bit GIF alpha cutoff; preserve straight RGB on visible edges to avoid light/dark halos
    opaque_mask = alpha.point(lambda a: 255 if a >= 128 else 0)
    transparent_mask = alpha.point(lambda a: 255 if a < 128 else 0)

    # Fill fully-transparent regions with a neutral ink tone before quantization so (0,0,0)
    # empty pixels do not pollute the 255-color adaptive palette.
    rgb_clean = Image.new("RGB", frame.size, (46, 29, 24))
    rgb_clean.paste(frame.convert("RGB"), (0, 0), mask=opaque_mask)

    quantized = rgb_clean.quantize(
        colors=255,
        method=Image.Quantize.MEDIANCUT,
        dither=Image.Dither.FLOYDSTEINBERG,
    )
    quantized.paste(255, mask=transparent_mask)
    quantized.info["transparency"] = 255
    return quantized


def _quantize_solid_frame(frame: Image.Image, bg_rgb: Tuple[int, int, int]) -> Image.Image:
    bg = Image.new("RGBA", frame.size, (*bg_rgb, 255))
    composited = Image.alpha_composite(bg, frame).convert("RGB")
    return composited.quantize(
        colors=256,
        method=Image.Quantize.MEDIANCUT,
        dither=Image.Dither.FLOYDSTEINBERG,
    )


def render_petpet_frames(image_bytes: bytes, params: GifParams) -> List[Image.Image]:
    """Render the 5 RGBA composite frames for preview or GIF encoding."""
    target = _prepare_target_image(image_bytes, params)
    hands = _load_hand_sprites()
    size = (params.resolution, params.resolution)

    rgba_frames: List[Image.Image] = []
    for idx in range(FRAME_COUNT):
        frame = Image.new("RGBA", size, (0, 0, 0, 0))
        ax, ay, aw, ah = _compute_frame_box(idx, params)
        squished = target.resize((aw, ah), Image.Resampling.LANCZOS)
        _safe_alpha_composite(frame, squished, (ax, ay))

        hand = hands[idx]
        if params.flip_hand:
            hand = ImageOps.mirror(hand)
        if hand.size != size:
            hand = hand.resize(size, Image.Resampling.LANCZOS)
        frame.alpha_composite(hand, dest=(0, 0))
        rgba_frames.append(frame)

    return rgba_frames


def render_petpet_gif(image_bytes: bytes, params: GifParams) -> bytes:
    """Render a looping Petpet animated GIF and return raw GIF bytes."""
    rgba_frames = render_petpet_frames(image_bytes, params)
    buf = BytesIO()

    if params.background_mode == "solid":
        bg_rgb = hex_to_rgb(params.background_color)
        pal_frames = [_quantize_solid_frame(f, bg_rgb) for f in rgba_frames]
        pal_frames[0].save(
            buf,
            format="GIF",
            save_all=True,
            append_images=pal_frames[1:],
            duration=params.frame_delay_ms,
            loop=0,
            optimize=True,
        )
    else:
        pal_frames = [_quantize_transparent_frame(f) for f in rgba_frames]
        pal_frames[0].save(
            buf,
            format="GIF",
            save_all=True,
            append_images=pal_frames[1:],
            duration=params.frame_delay_ms,
            loop=0,
            transparency=255,
            disposal=2,
            optimize=False,
        )

    return buf.getvalue()
