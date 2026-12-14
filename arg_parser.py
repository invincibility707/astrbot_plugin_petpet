"""Command argument parser supporting shortcuts and key=value overrides."""
from dataclasses import dataclass, replace
import re
from typing import Dict, Optional, Tuple

from .settings import (
    MAX_DELAY_MS,
    MAX_OFFSET,
    MAX_RESOLUTION,
    MAX_SCALE,
    MAX_SQUISH,
    MIN_DELAY_MS,
    MIN_OFFSET,
    MIN_RESOLUTION,
    MIN_SCALE,
    MIN_SQUISH,
    GifParams,
    normalize_hex_color,
)

_QQ_RE = re.compile(r"^[1-9][0-9]{4,12}$")
_KV_RE = re.compile(r"^([^\s=:：]+)\s*[=:：]\s*(\S+)$")
_HEX_RE = re.compile(r"^#?[0-9A-Fa-f]{6}$")

HELP_TOKENS = {"help", "-h", "--help", "帮助", "说明", "用法", "?", "？"}

# Speed presets -> frame_delay_ms
SPEED_PRESETS: Dict[str, int] = {
    "极慢": 140,
    "超慢": 140,
    "很慢": 110,
    "慢": 85,
    "慢速": 85,
    "温柔": 85,
    "轻摸": 85,
    "正常": 60,
    "默认速度": 60,
    "中速": 60,
    "快": 30,
    "快速": 30,
    "很快": 20,
    "超快": 20,
    "狂摸": 20,
    "鬼畜": 20,
    "加速": 25,
}

# Named background color shorthands
NAMED_COLORS: Dict[str, str] = {
    "白": "#FFFFFF",
    "白色": "#FFFFFF",
    "white": "#FFFFFF",
    "黑": "#1E1E1E",
    "黑色": "#1E1E1E",
    "black": "#1E1E1E",
    "粉": "#FFE4EE",
    "粉色": "#FFE4EE",
    "pink": "#FFE4EE",
    "蓝": "#D8EEFF",
    "蓝色": "#D8EEFF",
    "blue": "#D8EEFF",
}

_BOOL_TRUE = {"1", "true", "yes", "y", "on", "是", "开", "开启"}
_BOOL_FALSE = {"0", "false", "no", "n", "off", "否", "关", "关闭"}


@dataclass(frozen=True)
class ParsedPetpetArgs:
    """Parsed command overrides, optional explicit QQ, and help/error flags."""

    params: GifParams
    explicit_qq: str = ""
    show_help: bool = False
    error: str = ""


def _parse_strict_bool(raw: str) -> Optional[bool]:
    key = raw.strip().casefold()
    if key in _BOOL_TRUE:
        return True
    if key in _BOOL_FALSE:
        return False
    return None


def _apply_kv(params: GifParams, key: str, value: str) -> Tuple[GifParams, str]:
    k = key.strip().casefold()
    v = value.strip()

    if k in {"速度", "延迟", "帧延迟", "delay", "ms", "speed"}:
        if v in SPEED_PRESETS:
            return replace(params, frame_delay_ms=SPEED_PRESETS[v]), ""
        try:
            num = int(round(float(v.rstrip("msMS"))))
        except ValueError:
            return params, f"参数 `{key}` 需要填写 {MIN_DELAY_MS}~{MAX_DELAY_MS} 的整数（毫秒）或 慢/快/鬼畜。"
        if not (MIN_DELAY_MS <= num <= MAX_DELAY_MS):
            return params, f"帧延迟 `{num}` 超出范围，支持 {MIN_DELAY_MS}~{MAX_DELAY_MS} ms（越小越快）。"
        return replace(params, frame_delay_ms=num), ""

    if k in {"帧率", "fps"}:
        try:
            fps = float(v)
        except ValueError:
            return params, f"参数 `{key}` 需要填写 3~50 之间的数字。"
        if not (3.0 <= fps <= 50.0):
            return params, f"帧率 `{v}` 超出范围，支持 3~50 FPS。"
        delay_ms = max(MIN_DELAY_MS, min(MAX_DELAY_MS, int(round(1000.0 / fps))))
        return replace(params, frame_delay_ms=delay_ms), ""

    if k in {"挤压", "形变", "压扁", "squish"}:
        try:
            num = float(v)
        except ValueError:
            return params, f"参数 `{key}` 需要填写 {MIN_SQUISH}~{MAX_SQUISH} 之间的数字。"
        if not (MIN_SQUISH <= num <= MAX_SQUISH):
            return params, f"挤压幅度 `{v}` 超出范围，支持 {MIN_SQUISH}~{MAX_SQUISH}（默认 1.25）。"
        return replace(params, squish=num), ""

    if k in {"缩放", "比例", "scale"}:
        try:
            num = float(v)
        except ValueError:
            return params, f"参数 `{key}` 需要填写 {MIN_SCALE}~{MAX_SCALE} 之间的数字。"
        if not (MIN_SCALE <= num <= MAX_SCALE):
            return params, f"缩放比例 `{v}` 超出范围，支持 {MIN_SCALE}~{MAX_SCALE}（默认 0.875）。"
        return replace(params, scale=num), ""

    if k in {"偏移x", "x偏移", "ox", "x", "offset_x"}:
        try:
            num = int(round(float(v)))
        except ValueError:
            return params, f"参数 `{key}` 需要填写 {MIN_OFFSET}~{MAX_OFFSET} 的整数。"
        if not (MIN_OFFSET <= num <= MAX_OFFSET):
            return params, f"水平偏移 `{num}` 超出范围，支持 {MIN_OFFSET}~{MAX_OFFSET}。"
        return replace(params, offset_x=num), ""

    if k in {"偏移y", "y偏移", "oy", "y", "offset_y"}:
        try:
            num = int(round(float(v)))
        except ValueError:
            return params, f"参数 `{key}` 需要填写 {MIN_OFFSET}~{MAX_OFFSET} 的整数。"
        if not (MIN_OFFSET <= num <= MAX_OFFSET):
            return params, f"垂直偏移 `{num}` 超出范围，支持 {MIN_OFFSET}~{MAX_OFFSET}。"
        return replace(params, offset_y=num), ""

    if k in {"尺寸", "大小", "分辨率", "size", "resolution", "res"}:
        try:
            num = int(round(float(v.rstrip("pxPX"))))
        except ValueError:
            return params, f"参数 `{key}` 需要填写 {MIN_RESOLUTION}~{MAX_RESOLUTION} 的整数像素。"
        if not (MIN_RESOLUTION <= num <= MAX_RESOLUTION):
            return params, f"输出尺寸 `{num}` 超出范围，支持 {MIN_RESOLUTION}~{MAX_RESOLUTION} 像素。"
        return replace(params, resolution=num), ""

    if k in {"圆形", "圆", "裁剪", "circle", "circle_crop"}:
        flag = _parse_strict_bool(v)
        if flag is None:
            return params, f"参数 `{key}` 仅支持 是/否 或 true/false。"
        return replace(params, circle_crop=flag), ""

    if k in {"翻转", "镜像", "flip"}:
        flag = _parse_strict_bool(v)
        if flag is None:
            return params, f"参数 `{key}` 仅支持 是/否 或 true/false。"
        return replace(params, flip=flag), ""

    if k in {"反手", "手掌翻转", "flip_hand"}:
        flag = _parse_strict_bool(v)
        if flag is None:
            return params, f"参数 `{key}` 仅支持 是/否 或 true/false。"
        return replace(params, flip_hand=flag), ""

    if k in {"背景", "底色", "颜色", "bg", "background", "color"}:
        lv = v.casefold()
        if lv in {"透明", "transparent", "none", "无"}:
            return replace(params, background_mode="transparent"), ""
        if lv in NAMED_COLORS:
            return replace(
                params, background_mode="solid", background_color=NAMED_COLORS[lv]
            ), ""
        if _HEX_RE.match(v):
            return replace(
                params,
                background_mode="solid",
                background_color=normalize_hex_color(v),
            ), ""
        return (
            params,
            f"背景色 `{v}` 格式无效，支持 透明、白/黑/粉/蓝 或 6 位十六进制色号（如 #FFFFFF）。",
        )

    return (
        params,
        f"未识别的参数名 `{key}`。支持：速度/延迟/帧率、挤压、缩放、偏移x、偏移y、尺寸、圆形、翻转、反手、背景。",
    )


def parse_petpet_args(body: str, base: GifParams) -> ParsedPetpetArgs:
    """Parse shortcut modifiers, key=value overrides, and optional QQ number."""
    text = (body or "").strip()
    if not text:
        return ParsedPetpetArgs(params=base)

    # Normalize spaces around '=' or ':' only when users type '速度 = 30'
    normalized = re.sub(r"\s*([=:：])\s*", r"\1", text)
    tokens = normalized.split()

    if len(tokens) == 1 and tokens[0].casefold() in HELP_TOKENS:
        return ParsedPetpetArgs(params=base, show_help=True)

    params = base
    explicit_qq = ""

    for token in tokens:
        low = token.casefold()
        if low in HELP_TOKENS:
            return ParsedPetpetArgs(params=base, show_help=True)

        # Explicit QQ number (only accept the first numeric QQ token)
        if not explicit_qq and _QQ_RE.match(token):
            explicit_qq = token
            continue

        # key=value or key:value
        kv_match = _KV_RE.match(token)
        if kv_match:
            params, err = _apply_kv(params, kv_match.group(1), kv_match.group(2))
            if err:
                return ParsedPetpetArgs(params=params, explicit_qq=explicit_qq, error=err)
            continue

        # Built-in shortcut modifiers
        if token in SPEED_PRESETS:
            params = replace(params, frame_delay_ms=SPEED_PRESETS[token])
        elif low in {"圆形", "圆", "圆头", "circle"}:
            params = replace(params, circle_crop=True)
        elif low in {"方形", "方", "原图", "square"}:
            params = replace(params, circle_crop=False)
        elif low in {"翻转", "镜像", "flip"}:
            params = replace(params, flip=True)
        elif low in {"正放", "不翻转", "noflip"}:
            params = replace(params, flip=False)
        elif low in {"左手", "反手"}:
            params = replace(params, flip_hand=True)
        elif low in {"右手", "正手"}:
            params = replace(params, flip_hand=False)
        elif low in {"透明", "透明底", "transparent"}:
            params = replace(params, background_mode="transparent")
        elif low in {"白底", "白色底"}:
            params = replace(params, background_mode="solid", background_color="#FFFFFF")
        elif low in {"黑底", "黑色底"}:
            params = replace(params, background_mode="solid", background_color="#1E1E1E")
        elif low in {"粉底", "粉色底"}:
            params = replace(params, background_mode="solid", background_color="#FFE4EE")
        elif low in {"蓝底", "蓝色底"}:
            params = replace(params, background_mode="solid", background_color="#D8EEFF")
        # Other free-form plain tokens (e.g. playful group words or stripped nickname remnants)
        # are safely ignored so group usage stays forgiving.

    return ParsedPetpetArgs(params=params, explicit_qq=explicit_qq)
