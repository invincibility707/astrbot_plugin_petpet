"""Configuration models and validation for astrbot_plugin_petpet."""
from dataclasses import dataclass, field
import re
from typing import Any, Mapping, Tuple

_HEX_COLOR_RE = re.compile(r"^#?([0-9A-Fa-f]{6})$")

# Canonical defaults aligned with benisland / toolwa petpet generator
DEFAULT_DELAY_MS = 60
DEFAULT_SQUISH = 1.25
DEFAULT_SCALE = 0.875
DEFAULT_RESOLUTION = 112

MIN_DELAY_MS = 20
MAX_DELAY_MS = 300
MIN_SQUISH = 0.0
MAX_SQUISH = 3.0
MIN_SCALE = 0.2
MAX_SCALE = 2.0
MIN_OFFSET = -60
MAX_OFFSET = 60
MIN_RESOLUTION = 64
MAX_RESOLUTION = 512


def clamp_int(value: Any, default: int, low: int, high: int) -> int:
    try:
        if isinstance(value, bool):
            return default
        num = int(round(float(value)))
    except (TypeError, ValueError):
        return default
    return max(low, min(high, num))


def clamp_float(value: Any, default: float, low: float, high: float) -> float:
    try:
        if isinstance(value, bool):
            return default
        num = float(value)
    except (TypeError, ValueError):
        return default
    if num != num:  # NaN guard
        return default
    return max(low, min(high, num))


def parse_bool(value: Any, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        text = value.strip().casefold()
        if text in {"1", "true", "yes", "y", "on", "是", "开", "开启"}:
            return True
        if text in {"0", "false", "no", "n", "off", "否", "关", "关闭"}:
            return False
    return default


def normalize_hex_color(value: Any, default: str = "#FFFFFF") -> str:
    if not isinstance(value, str):
        return default
    match = _HEX_COLOR_RE.match(value.strip())
    if not match:
        return default
    return f"#{match.group(1).upper()}"


def hex_to_rgb(color: str) -> Tuple[int, int, int]:
    norm = normalize_hex_color(color, "#FFFFFF")
    return (int(norm[1:3], 16), int(norm[3:5], 16), int(norm[5:7], 16))


@dataclass(frozen=True)
class GifParams:
    """Configurable parameters for Petpet GIF rendering."""

    frame_delay_ms: int = DEFAULT_DELAY_MS
    squish: float = DEFAULT_SQUISH
    scale: float = DEFAULT_SCALE
    offset_x: int = 0
    offset_y: int = 0
    resolution: int = DEFAULT_RESOLUTION
    circle_crop: bool = True
    flip: bool = False
    flip_hand: bool = False
    background_mode: str = "transparent"
    background_color: str = "#FFFFFF"

    @classmethod
    def from_mapping(cls, raw: Any) -> "GifParams":
        data = raw if isinstance(raw, Mapping) else {}
        bg_mode = str(data.get("background_mode", "transparent") or "transparent").strip().casefold()
        if bg_mode not in {"transparent", "solid"}:
            bg_mode = "transparent"
        return cls(
            frame_delay_ms=clamp_int(
                data.get("frame_delay_ms"), DEFAULT_DELAY_MS, MIN_DELAY_MS, MAX_DELAY_MS
            ),
            squish=clamp_float(data.get("squish"), DEFAULT_SQUISH, MIN_SQUISH, MAX_SQUISH),
            scale=clamp_float(data.get("scale"), DEFAULT_SCALE, MIN_SCALE, MAX_SCALE),
            offset_x=clamp_int(data.get("offset_x"), 0, MIN_OFFSET, MAX_OFFSET),
            offset_y=clamp_int(data.get("offset_y"), 0, MIN_OFFSET, MAX_OFFSET),
            resolution=clamp_int(
                data.get("resolution"), DEFAULT_RESOLUTION, MIN_RESOLUTION, MAX_RESOLUTION
            ),
            circle_crop=parse_bool(data.get("circle_crop"), True),
            flip=parse_bool(data.get("flip"), False),
            flip_hand=parse_bool(data.get("flip_hand"), False),
            background_mode=bg_mode,
            background_color=normalize_hex_color(data.get("background_color"), "#FFFFFF"),
        )


@dataclass(frozen=True)
class PluginSettings:
    """Top-level plugin configuration loaded from AstrBot WebUI."""

    enabled: bool = True
    gif: GifParams = field(default_factory=GifParams)
    show_caption: bool = False
    caption_template: str = "摸了摸 {target} 的头~"
    cooldown_seconds: int = 3
    avatar_cache_ttl_minutes: int = 30
    avatar_cache_max_entries: int = 128
    request_timeout_seconds: int = 8

    @classmethod
    def from_config(cls, config: Any) -> "PluginSettings":
        data = config if isinstance(config, Mapping) else {}
        general = data.get("general") if isinstance(data.get("general"), Mapping) else data
        gif_raw = data.get("gif") if isinstance(data.get("gif"), Mapping) else data
        reply_raw = data.get("reply") if isinstance(data.get("reply"), Mapping) else data
        cache_raw = data.get("cache") if isinstance(data.get("cache"), Mapping) else data

        tpl = str(reply_raw.get("caption_template", "摸了摸 {target} 的头~") or "").strip()
        if not tpl:
            tpl = "摸了摸 {target} 的头~"

        return cls(
            enabled=parse_bool(general.get("enabled"), True),
            gif=GifParams.from_mapping(gif_raw),
            show_caption=parse_bool(reply_raw.get("show_caption"), False),
            caption_template=tpl,
            cooldown_seconds=clamp_int(general.get("cooldown_seconds"), 3, 0, 300),
            avatar_cache_ttl_minutes=clamp_int(
                cache_raw.get("avatar_cache_ttl_minutes"), 30, 0, 1440
            ),
            avatar_cache_max_entries=clamp_int(
                cache_raw.get("avatar_cache_max_entries"), 128, 0, 512
            ),
            request_timeout_seconds=clamp_int(
                cache_raw.get("request_timeout_seconds"), 8, 3, 30
            ),
        )
