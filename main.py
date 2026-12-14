"""AstrBot entertainment plugin: /摸摸头 animated Petpet GIF generator."""
import asyncio
import re
from time import monotonic
from typing import Any, Dict, List, Optional, Tuple

from astrbot.api import AstrBotConfig, logger
from astrbot.api.event import AstrMessageEvent, filter
from astrbot.api.message_components import Image, Plain
from astrbot.api.star import Context, Star

from .arg_parser import parse_petpet_args
from .avatar_fetcher import AvatarFetcher, is_valid_qq
from .petpet_render import RenderError, clear_asset_cache, render_petpet_gif
from .settings import GifParams, PluginSettings

PLUGIN_ID = "astrbot_plugin_petpet"
PLUGIN_DISPLAY_NAME = "摸摸头生成器"
PLUGIN_VERSION = "v1.1.0"

_CMD_WORDS = ("摸摸头", "摸头", "rua", "petpet")
_CQ_AT_RE = re.compile(r"\[CQ:at,[^\]]+\]")


def command_body(event: AstrMessageEvent) -> str:
    """Return raw command argument text after the command trigger word."""
    raw = (event.get_message_str() or "").strip()
    if not raw:
        return ""
    parts = raw.split(maxsplit=1)
    return parts[1].strip() if len(parts) == 2 else ""


def _get_message_chain(event: AstrMessageEvent) -> List[Any]:
    msg_obj = getattr(event, "message_obj", None)
    chain = getattr(msg_obj, "message", None)
    return chain if isinstance(chain, list) else []


def _is_image_component(comp: Any) -> bool:
    name = type(comp).__name__
    if name == "Image":
        return True
    return hasattr(comp, "url") and hasattr(comp, "file") and not hasattr(comp, "qq")


def _is_at_component(comp: Any) -> bool:
    name = type(comp).__name__
    return name == "At" or hasattr(comp, "qq")


def _is_reply_component(comp: Any) -> bool:
    name = type(comp).__name__
    return name == "Reply" or (hasattr(comp, "sender_id") and hasattr(comp, "chain"))


def _is_plain_component(comp: Any) -> bool:
    return type(comp).__name__ == "Plain" or (
        hasattr(comp, "text") and not _is_at_component(comp) and not _is_reply_component(comp)
    )


def _strip_at_tokens(body: str, target_qq: str, target_name: str) -> str:
    text = body.strip()
    if target_qq:
        text = re.sub(rf"@\s*{re.escape(target_qq)}\b", "", text)
    if target_name:
        text = re.sub(rf"@\s*{re.escape(target_name)}", "", text)
    text = _CQ_AT_RE.sub("", text)
    return " ".join(text.split())


def _contains_command_word(text: str) -> bool:
    low = (text or "").casefold()
    return any(word in low for word in _CMD_WORDS)


def _format_help_text(settings: PluginSettings) -> str:
    g = settings.gif
    crop_str = "圆形" if g.circle_crop else "方形"
    bg_str = "透明底" if g.background_mode == "transparent" else f"纯色({g.background_color})"
    flip_str = "镜像" if g.flip else "正放"
    cd_str = f"{settings.cooldown_seconds} 秒" if settings.cooldown_seconds > 0 else "无冷却"
    return (
        f"✋ {PLUGIN_DISPLAY_NAME}（{PLUGIN_VERSION}）使用说明\n"
        "【核心指令】\n"
        "• /摸摸头 [@群友 | QQ号 | 附图 | 回复消息] [参数...]\n"
        "• 快捷别名：/摸头、/rua、/petpet\n"
        "• 帮助说明：/摸摸头帮助（别名 /摸头帮助、/petpet帮助）\n"
        "\n"
        "【目标识别优先级】\n"
        "1. 消息附带的图片 / 回复消息中的图片\n"
        "2. @群友（也支持 /摸摸头 @机器人）\n"
        "3. 直接跟 QQ 号（如 /摸摸头 10001）\n"
        "4. 回复某人的文字消息（取对方头像）\n"
        "5. 不带目标时默认摸自己\n"
        "\n"
        "【常用快捷词（可自由组合）】\n"
        "• 速度：极慢 / 很慢 / 慢 / 正常 / 快 / 很快 / 鬼畜\n"
        "• 裁剪与朝向：圆形 / 方形 / 翻转 / 正放 / 反手 / 正手\n"
        "• 背景：透明 / 白底 / 黑底 / 粉底 / 蓝底\n"
        "\n"
        "【精细参数（key=value 临时覆盖）】\n"
        "• 速度=20~300（每帧毫秒，越小越快）或 帧率=3~50\n"
        "• 挤压=0.0~3.0 | 缩放=0.2~2.0 | 尺寸=64~512\n"
        "• 偏移x=-60~60 | 偏移y=-60~60 | 背景=#FFFFFF\n"
        "示例：/摸摸头 @群友 鬼畜 方形 挤压=1.5 尺寸=192\n"
        "\n"
        f"【当前默认配置】延迟 {g.frame_delay_ms}ms | 挤压 {g.squish:g} | 缩放 {g.scale:g} | "
        f"{g.resolution}px | {crop_str} | {flip_str} | {bg_str} | 冷却 {cd_str}"
    )


class PetpetPlugin(Star):
    """AstrBot plugin that generates animated Petpet (摸摸头) GIF stickers."""

    def __init__(self, context: Context, config: Optional[AstrBotConfig] = None):
        super().__init__(context)
        self.settings = PluginSettings.from_config(config)
        self.fetcher = AvatarFetcher(
            ttl_minutes=self.settings.avatar_cache_ttl_minutes,
            max_entries=self.settings.avatar_cache_max_entries,
            timeout_seconds=self.settings.request_timeout_seconds,
        )
        self._cooldowns: Dict[str, float] = {}

    def _cooldown_remaining(self, user_key: str) -> int:
        seconds = self.settings.cooldown_seconds
        if seconds <= 0:
            return 0
        now = monotonic()
        until = self._cooldowns.get(user_key, 0.0)
        if until > now:
            return max(1, int(until - now + 0.99))
        return 0

    def _record_cooldown(self, user_key: str) -> None:
        seconds = self.settings.cooldown_seconds
        if seconds <= 0:
            return
        now = monotonic()
        if len(self._cooldowns) > 512:
            self._cooldowns = {k: v for k, v in self._cooldowns.items() if v > now}
        self._cooldowns[user_key] = now + seconds

    @staticmethod
    def _extract_at_target(event: AstrMessageEvent) -> Tuple[str, str]:
        """Extract @target (qq, display_name). Supports petting @bot after command word."""
        self_id = str(
            (event.get_self_id() if callable(getattr(event, "get_self_id", None)) else "")
            or ""
        ).strip()
        chain = _get_message_chain(event)

        non_bot_target: Tuple[str, str] = ("", "")
        post_cmd_bot_target: Tuple[str, str] = ("", "")
        seen_cmd = False

        for comp in chain:
            if _is_plain_component(comp):
                if _contains_command_word(str(getattr(comp, "text", "") or "")):
                    seen_cmd = True
                continue
            if _is_at_component(comp):
                qq = str(getattr(comp, "qq", "") or "").strip()
                if not qq or qq.casefold() == "all":
                    continue
                name = str(getattr(comp, "name", "") or "").strip().lstrip("@")
                if qq != self_id:
                    if not non_bot_target[0]:
                        non_bot_target = (qq, name or f"群友{qq[-4:]}")
                elif seen_cmd and not post_cmd_bot_target[0]:
                    post_cmd_bot_target = (qq, name or "机器人")

        if non_bot_target[0]:
            return non_bot_target
        if post_cmd_bot_target[0]:
            return post_cmd_bot_target
        return "", ""

    @staticmethod
    def _extract_images_and_reply(
        event: AstrMessageEvent,
    ) -> Tuple[Optional[Any], Optional[Any], str, str]:
        """Return (attached_img, reply_img, reply_sender_id, reply_sender_name)."""
        chain = _get_message_chain(event)
        attached_img = None
        reply_img = None
        reply_sender_id = ""
        reply_sender_name = ""

        for comp in chain:
            if attached_img is None and _is_image_component(comp):
                attached_img = comp
            elif _is_reply_component(comp):
                if not reply_sender_id:
                    sid = str(getattr(comp, "sender_id", "") or "").strip()
                    if sid:
                        reply_sender_id = sid
                        sname = str(getattr(comp, "sender_nickname", "") or "").strip()
                        reply_sender_name = sname or f"群友{sid[-4:]}"
                if reply_img is None:
                    r_chain = getattr(comp, "chain", None)
                    if isinstance(r_chain, list):
                        for r_comp in r_chain:
                            if _is_image_component(r_comp):
                                reply_img = r_comp
                                break

        return attached_img, reply_img, reply_sender_id, reply_sender_name

    def _format_caption(self, sender_name: str, target_name: str) -> str:
        tpl = self.settings.caption_template
        try:
            return tpl.format(sender=sender_name, target=target_name)
        except (KeyError, ValueError, IndexError):
            return f"摸了摸 {target_name} 的头~"

    @filter.command("摸摸头帮助", alias={"摸头帮助", "petpet帮助"})
    async def cmd_petpet_help(self, event: AstrMessageEvent):
        """Show usage instructions and current default GIF configuration."""
        yield event.plain_result(_format_help_text(self.settings))

    @filter.command("摸摸头", alias={"摸头", "rua", "petpet"})
    async def cmd_petpet(self, event: AstrMessageEvent):
        """Generate an animated Petpet GIF for the @mentioned user, image, or sender."""
        if not self.settings.enabled:
            yield event.plain_result("摸摸头功能当前已在插件配置中关闭。")
            return

        at_qq, at_name = self._extract_at_target(event)
        raw_body = command_body(event)
        cleaned_body = _strip_at_tokens(raw_body, at_qq, at_name)
        parsed = parse_petpet_args(cleaned_body, self.settings.gif)

        if parsed.show_help:
            yield event.plain_result(_format_help_text(self.settings))
            return

        if parsed.error:
            yield event.plain_result(
                f"参数有误：{parsed.error}\n发送 /摸摸头帮助 可查看全部可用参数。"
            )
            return

        sender_id = str(
            (event.get_sender_id() if callable(getattr(event, "get_sender_id", None)) else "")
            or ""
        ).strip()
        sender_name = str(
            (event.get_sender_name() if callable(getattr(event, "get_sender_name", None)) else "")
            or ""
        ).strip() or "你"

        user_key = sender_id or getattr(event, "unified_msg_origin", "global")
        remain = self._cooldown_remaining(user_key)
        if remain > 0:
            yield event.plain_result(f"手速太快啦，请 {remain} 秒后再摸吧~")
            return

        attached_img, reply_img, reply_sender_id, reply_sender_name = (
            self._extract_images_and_reply(event)
        )

        # Target resolution priority:
        # 1. Attached image -> 2. Replied image -> 3. @target -> 4. Explicit QQ
        # -> 5. Replied sender avatar -> 6. Sender self avatar
        source_bytes: Optional[bytes] = None
        target_name = sender_name
        source_desc = "头像"

        if attached_img is not None:
            source_desc = "附带图片"
            target_name = "这张图"
            source_bytes = await self.fetcher.extract_component_image(attached_img)
        elif reply_img is not None:
            source_desc = "引用图片"
            target_name = "这张图"
            source_bytes = await self.fetcher.extract_component_image(reply_img)
        else:
            target_qq = ""
            if at_qq:
                target_qq = at_qq
                target_name = at_name or f"群友{at_qq[-4:]}"
            elif parsed.explicit_qq:
                target_qq = parsed.explicit_qq
                target_name = f"群友{parsed.explicit_qq[-4:]}"
            elif reply_sender_id:
                target_qq = reply_sender_id
                target_name = reply_sender_name or f"群友{reply_sender_id[-4:]}"
            elif sender_id:
                target_qq = sender_id
                target_name = sender_name

            if not is_valid_qq(target_qq):
                yield event.plain_result(
                    "未能识别有效的 QQ 头像目标，可直接附带一张图片或输入 QQ 号（例如 /摸摸头 10001）。"
                )
                return

            source_bytes = await self.fetcher.fetch_qq_avatar(target_qq)

        if not source_bytes:
            yield event.plain_result(
                f"获取目标{source_desc}失败，请稍后重试或直接附带图片再试一次。"
            )
            return

        try:
            gif_bytes = await asyncio.to_thread(render_petpet_gif, source_bytes, parsed.params)
        except RenderError as exc:
            logger.warning(f"[摸摸头] 生成 GIF 失败：{exc}")
            yield event.plain_result(f"生成摸摸头动图失败：{exc}")
            return
        except Exception as exc:
            logger.warning(f"[摸摸头] 渲染异常：{exc}")
            yield event.plain_result("生成摸摸头动图时发生未知异常，请稍后再试。")
            return

        self._record_cooldown(user_key)

        components: List[Any] = []
        if self.settings.show_caption:
            components.append(Plain(self._format_caption(sender_name, target_name)))
        components.append(Image.fromBytes(gif_bytes))
        yield event.chain_result(components)

    async def terminate(self):
        """Release aiohttp session, memory caches, and cooldown records."""
        await self.fetcher.close()
        self._cooldowns.clear()
        clear_asset_cache()
        logger.info(f"{PLUGIN_DISPLAY_NAME} 已卸载并清理缓存资源。")
