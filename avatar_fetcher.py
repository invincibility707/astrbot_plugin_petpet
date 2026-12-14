"""Async aiohttp avatar and image fetcher with LRU + TTL memory cache."""
import asyncio
import base64
from collections import OrderedDict
from pathlib import Path
from time import monotonic
from typing import Any, Optional, Tuple

import aiohttp
from astrbot.api import logger

MAX_IMAGE_BYTES = 8 * 1024 * 1024
USER_AGENT = "AstrBot-Petpet-Plugin/1.0"


def is_valid_qq(qq: str) -> bool:
    text = (qq or "").strip()
    return 5 <= len(text) <= 13 and text.isascii() and text.isdecimal() and text[0] != "0"


def looks_like_image(data: bytes) -> bool:
    if len(data) < 12:
        return False
    if data.startswith(b"\xff\xd8\xff"):  # JPEG
        return True
    if data.startswith(b"\x89PNG\r\n\x1a\n"):  # PNG
        return True
    if data.startswith((b"GIF87a", b"GIF89a")):  # GIF
        return True
    if data.startswith(b"RIFF") and data[8:12] == b"WEBP":  # WEBP
        return True
    if data.startswith(b"BM"):  # BMP
        return True
    return False


def _strip_file_scheme(raw: str) -> str:
    text = raw.strip()
    if text.startswith("file:///"):
        rest = text[8:]
        # Windows drive path e.g. file:///C:/foo or POSIX /tmp/foo
        if len(rest) >= 2 and rest[1] == ":":
            return rest
        return "/" + rest
    if text.startswith("file://"):
        return text[7:]
    return text


def _read_local_file_sync(path_str: str) -> Optional[bytes]:
    try:
        path = Path(path_str)
        if not path.is_file():
            return None
        if path.stat().st_size > MAX_IMAGE_BYTES:
            return None
        data = path.read_bytes()
        return data if looks_like_image(data) else None
    except OSError:
        return None


class AvatarFetcher:
    """Fetches QQ avatars and message images asynchronously with in-memory caching."""

    def __init__(
        self,
        *,
        ttl_minutes: int = 30,
        max_entries: int = 128,
        timeout_seconds: int = 8,
    ) -> None:
        self._ttl_seconds = max(0, int(ttl_minutes)) * 60.0
        self._max_entries = max(0, int(max_entries))
        self._timeout_seconds = max(3, int(timeout_seconds))
        self._session: Optional[aiohttp.ClientSession] = None
        self._closed = False
        self._cache: "OrderedDict[str, Tuple[float, bytes]]" = OrderedDict()

    def _get_session(self) -> Optional[aiohttp.ClientSession]:
        if self._closed:
            return None
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(
                connector=aiohttp.TCPConnector(limit=12, limit_per_host=8),
                trust_env=True,
                headers={"User-Agent": USER_AGENT},
            )
        return self._session

    def _cache_get(self, key: str) -> Optional[bytes]:
        if self._ttl_seconds <= 0 or self._max_entries <= 0:
            return None
        item = self._cache.get(key)
        if item is None:
            return None
        expires_at, data = item
        if monotonic() >= expires_at:
            self._cache.pop(key, None)
            return None
        self._cache.move_to_end(key)
        return data

    def _cache_put(self, key: str, data: bytes) -> None:
        if self._ttl_seconds <= 0 or self._max_entries <= 0 or not data:
            return
        self._cache[key] = (monotonic() + self._ttl_seconds, data)
        self._cache.move_to_end(key)
        while len(self._cache) > self._max_entries:
            self._cache.popitem(last=False)

    async def fetch_url(self, url: str) -> Optional[bytes]:
        url = (url or "").strip()
        if not (url.startswith("http://") or url.startswith("https://")):
            return None
        session = self._get_session()
        if session is None:
            return None
        timeout = aiohttp.ClientTimeout(
            total=float(self._timeout_seconds),
            sock_connect=min(4.0, float(self._timeout_seconds)),
        )
        try:
            async with session.get(url, timeout=timeout, allow_redirects=True) as resp:
                if resp.status != 200:
                    logger.warning(f"[摸摸头] 拉取图片返回状态码 {resp.status}")
                    return None
                buf = bytearray()
                async for chunk in resp.content.iter_chunked(65536):
                    buf.extend(chunk)
                    if len(buf) > MAX_IMAGE_BYTES:
                        logger.warning("[摸摸头] 目标图片体积超过 8 MiB 上限，已放弃。")
                        return None
                data = bytes(buf)
                if not looks_like_image(data):
                    logger.warning("[摸摸头] 拉取到的内容不是有效图片格式。")
                    return None
                return data
        except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
            logger.warning(f"[摸摸头] 拉取远程图片失败：{exc}")
            return None

    async def fetch_qq_avatar(self, qq: str) -> Optional[bytes]:
        qq = (qq or "").strip()
        if not is_valid_qq(qq):
            return None
        cache_key = f"qq:{qq}"
        cached = self._cache_get(cache_key)
        if cached is not None:
            return cached

        urls = (
            f"https://q1.qlogo.cn/g?b=qq&nk={qq}&s=640",
            f"https://q2.qlogo.cn/headimg_dl?dst_uin={qq}&spec=640",
        )
        for url in urls:
            data = await self.fetch_url(url)
            if data is not None:
                self._cache_put(cache_key, data)
                return data
        return None

    async def extract_component_image(self, comp: Any) -> Optional[bytes]:
        """Extract raw image bytes from an AstrBot Image message component."""
        if comp is None:
            return None

        # 1. Prefer AstrBot's built-in async converter if available
        converter = getattr(comp, "convert_to_base64", None)
        if callable(converter):
            try:
                res = converter()
                b64_str = await res if asyncio.iscoroutine(res) else res
                if isinstance(b64_str, str) and b64_str.strip():
                    raw_b64 = b64_str.strip()
                    if raw_b64.startswith("base64://"):
                        raw_b64 = raw_b64[9:]
                    decoded = base64.b64decode(raw_b64, validate=False)
                    if looks_like_image(decoded):
                        return decoded
            except Exception as exc:
                logger.info(f"[摸摸头] convert_to_base64 回退至 url/file 提取：{exc}")

        # 2. Check url and file fields
        for attr in ("url", "file"):
            val = getattr(comp, attr, None)
            if not isinstance(val, str) or not val.strip():
                continue
            text = val.strip()
            if text.startswith("base64://"):
                try:
                    decoded = base64.b64decode(text[9:], validate=False)
                    if looks_like_image(decoded):
                        return decoded
                except Exception:
                    continue
            elif text.startswith(("http://", "https://")):
                data = await self.fetch_url(text)
                if data is not None:
                    return data
            else:
                local_path = _strip_file_scheme(text)
                data = await asyncio.to_thread(_read_local_file_sync, local_path)
                if data is not None:
                    return data

        return None

    async def close(self) -> None:
        self._closed = True
        self._cache.clear()
        if self._session is not None and not self._session.closed:
            await self._session.close()
        self._session = None
