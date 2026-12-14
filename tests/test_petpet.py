"""Comprehensive offline unit tests for astrbot_plugin_petpet."""
import base64
from io import BytesIO
import json
from pathlib import Path
import sys
import unittest

PLUGIN_DIR = Path(__file__).resolve().parent.parent
WORKSPACE_DIR = PLUGIN_DIR.parent
if str(WORKSPACE_DIR) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_DIR))

from astrbot_plugin_petpet.tests._astrbot_stub import (  # noqa: E402
    AstrBotConfig,
    AstrMessageEvent,
    At,
    Context,
    Image as StubImage,
    Plain,
    Reply,
    install_stub,
)

install_stub()

from PIL import Image as PILImage  # noqa: E402

from astrbot_plugin_petpet.arg_parser import parse_petpet_args  # noqa: E402
from astrbot_plugin_petpet.avatar_fetcher import (  # noqa: E402
    AvatarFetcher,
    is_valid_qq,
    looks_like_image,
)
from astrbot_plugin_petpet.main import PetpetPlugin  # noqa: E402
from astrbot_plugin_petpet.petpet_render import (  # noqa: E402
    FRAME_COUNT,
    RenderError,
    _compute_frame_layout,
    render_petpet_gif,
)
from astrbot_plugin_petpet.settings import GifParams, PluginSettings  # noqa: E402


def _make_sample_png(
    size=(160, 160), color=(90, 180, 240, 255), accent=(255, 110, 130, 255)
) -> bytes:
    im = PILImage.new("RGBA", size, color)
    w, h = size
    # Left half gets an accent stripe so horizontal flip produces distinct pixels
    for y in range(h // 4, 3 * h // 4):
        for x in range(w // 8, w // 3):
            im.putpixel((x, y), accent)
    buf = BytesIO()
    im.save(buf, format="PNG")
    return buf.getvalue()


def _make_sample_animated_gif() -> bytes:
    f1 = PILImage.new("RGB", (64, 64), (240, 120, 120))
    f2 = PILImage.new("RGB", (64, 64), (120, 120, 240))
    buf = BytesIO()
    f1.save(buf, format="GIF", save_all=True, append_images=[f2], duration=80, loop=0)
    return buf.getvalue()


class TestMetadataAndSettings(unittest.TestCase):
    def test_metadata_yaml_and_schema_valid(self) -> None:
        meta_text = (PLUGIN_DIR / "metadata.yaml").read_text(encoding="utf-8")
        self.assertIn("name: astrbot_plugin_petpet", meta_text)
        self.assertIn("category: entertainment", meta_text)
        self.assertIn("author: 基米", meta_text)
        self.assertIn("https://github.com/invincibility707/astrbot_plugin_petpet", meta_text)

        schema = json.loads((PLUGIN_DIR / "_conf_schema.json").read_text(encoding="utf-8"))
        for section in ("general", "gif", "reply", "cache"):
            self.assertIn(section, schema)
            self.assertIn("items", schema[section])

        with PILImage.open(PLUGIN_DIR / "logo.png") as logo:
            self.assertEqual(logo.size, (256, 256))
            self.assertEqual(logo.format, "PNG")

    def test_settings_clamping_and_defaults(self) -> None:
        defaults = PluginSettings.from_config(None)
        self.assertTrue(defaults.enabled)
        self.assertEqual(defaults.cooldown_seconds, 3)
        self.assertFalse(defaults.show_caption)
        self.assertEqual(defaults.gif.frame_delay_ms, 60)
        self.assertAlmostEqual(defaults.gif.squish, 1.25)
        self.assertAlmostEqual(defaults.gif.scale, 0.875)
        self.assertEqual(defaults.gif.resolution, 112)
        self.assertTrue(defaults.gif.circle_crop)
        self.assertEqual(defaults.gif.background_mode, "transparent")

        clamped = PluginSettings.from_config(
            {
                "general": {"enabled": False, "cooldown_seconds": 999},
                "gif": {
                    "frame_delay_ms": 5,
                    "squish": 9.9,
                    "scale": 0.05,
                    "offset_x": -999,
                    "offset_y": 999,
                    "resolution": 2048,
                    "circle_crop": "false",
                    "flip": "yes",
                    "flip_hand": 1,
                    "background_mode": "solid",
                    "background_color": "ff88aa",
                },
                "reply": {"show_caption": True, "caption_template": "{sender} rua {target}"},
                "cache": {"avatar_cache_ttl_minutes": -5, "request_timeout_seconds": 1},
            }
        )
        self.assertFalse(clamped.enabled)
        self.assertEqual(clamped.cooldown_seconds, 300)
        self.assertEqual(clamped.gif.frame_delay_ms, 20)
        self.assertEqual(clamped.gif.squish, 3.0)
        self.assertEqual(clamped.gif.scale, 0.2)
        self.assertEqual(clamped.gif.offset_x, -60)
        self.assertEqual(clamped.gif.offset_y, 60)
        self.assertEqual(clamped.gif.resolution, 512)
        self.assertFalse(clamped.gif.circle_crop)
        self.assertTrue(clamped.gif.flip)
        self.assertTrue(clamped.gif.flip_hand)
        self.assertEqual(clamped.gif.background_mode, "solid")
        self.assertEqual(clamped.gif.background_color, "#FF88AA")
        self.assertEqual(clamped.avatar_cache_ttl_minutes, 0)
        self.assertEqual(clamped.request_timeout_seconds, 3)


class TestArgParser(unittest.TestCase):
    def test_shortcuts_and_qq(self) -> None:
        base = GifParams()
        res = parse_petpet_args("12345678 鬼畜 方形 翻转 反手 白底", base)
        self.assertEqual(res.error, "")
        self.assertEqual(res.explicit_qq, "12345678")
        self.assertEqual(res.params.frame_delay_ms, 20)
        self.assertFalse(res.params.circle_crop)
        self.assertTrue(res.params.flip)
        self.assertTrue(res.params.flip_hand)
        self.assertEqual(res.params.background_mode, "solid")
        self.assertEqual(res.params.background_color, "#FFFFFF")

    def test_kv_overrides(self) -> None:
        base = GifParams()
        res = parse_petpet_args(
            "速度=35 挤压=1.6 缩放=0.85 偏移x=-8 偏移y=10 尺寸=192 背景=#FFE4EE 圆形=否",
            base,
        )
        self.assertEqual(res.error, "")
        self.assertEqual(res.params.frame_delay_ms, 35)
        self.assertAlmostEqual(res.params.squish, 1.6)
        self.assertAlmostEqual(res.params.scale, 0.85)
        self.assertEqual(res.params.offset_x, -8)
        self.assertEqual(res.params.offset_y, 10)
        self.assertEqual(res.params.resolution, 192)
        self.assertEqual(res.params.background_mode, "solid")
        self.assertEqual(res.params.background_color, "#FFE4EE")
        self.assertFalse(res.params.circle_crop)

    def test_fps_and_transparent_reset(self) -> None:
        base = GifParams(background_mode="solid", background_color="#000000")
        res = parse_petpet_args("fps=10 背景=透明", base)
        self.assertEqual(res.error, "")
        self.assertEqual(res.params.frame_delay_ms, 100)
        self.assertEqual(res.params.background_mode, "transparent")

    def test_help_and_errors(self) -> None:
        base = GifParams()
        self.assertTrue(parse_petpet_args("帮助", base).show_help)
        self.assertTrue(parse_petpet_args("help", base).show_help)

        self.assertNotEqual(parse_petpet_args("速度=5", base).error, "")
        self.assertNotEqual(parse_petpet_args("挤压=abc", base).error, "")
        self.assertNotEqual(parse_petpet_args("尺寸=9999", base).error, "")
        self.assertNotEqual(parse_petpet_args("背景=notacolor", base).error, "")
        self.assertNotEqual(parse_petpet_args("未知参数=1", base).error, "")

        # Harmless group chatter does not fail
        ok = parse_petpet_args("乖乖 快", base)
        self.assertEqual(ok.error, "")
        self.assertEqual(ok.params.frame_delay_ms, 30)


class TestGifRenderer(unittest.TestCase):
    def test_web_reference_exact_frame_layout_parity(self) -> None:
        # Exact match to benisland / toolwa main.js defaults (112px, squish=1.25, scale=0.875)
        expected = [
            (14, 20, 98, 98, 0),
            (12, 33, 102, 84, 4),
            (8, 40, 111, 78, 9),
            (10, 33, 102, 84, 4),
            (12, 20, 98, 98, 0),
        ]
        params = GifParams()
        actual = [_compute_frame_layout(i, params) for i in range(FRAME_COUNT)]
        self.assertEqual(actual, expected)

    def test_default_transparent_gif_structure_and_pixels(self) -> None:
        sample = _make_sample_png()
        gif_bytes = render_petpet_gif(sample, GifParams())
        self.assertTrue(gif_bytes.startswith(b"GIF89a"))

        with PILImage.open(BytesIO(gif_bytes)) as im:
            self.assertEqual(im.format, "GIF")
            self.assertEqual(im.size, (112, 112))
            self.assertEqual(im.n_frames, FRAME_COUNT)
            self.assertEqual(im.info.get("duration"), 60)
            self.assertEqual(im.info.get("loop"), 0)

            im.seek(0)
            rgba = im.convert("RGBA")
            # Top-right corner should be fully transparent
            self.assertEqual(rgba.getpixel((108, 2))[3], 0)
            # Hand area (upper-left) should be opaque
            self.assertEqual(rgba.getpixel((35, 30))[3], 255)
            # Avatar area (center-lower) should be opaque
            self.assertEqual(rgba.getpixel((64, 80))[3], 255)

    def test_solid_background_and_custom_size(self) -> None:
        sample = _make_sample_png(size=(200, 120))  # non-square input
        gif_bytes = render_petpet_gif(
            sample,
            GifParams(
                resolution=160,
                frame_delay_ms=80,
                background_mode="solid",
                background_color="#FFE4EE",
            ),
        )
        with PILImage.open(BytesIO(gif_bytes)) as im:
            self.assertEqual(im.size, (160, 160))
            self.assertEqual(im.n_frames, FRAME_COUNT)
            self.assertEqual(im.info.get("duration"), 80)
            rgb = im.convert("RGB")
            r, g, b = rgb.getpixel((156, 4))
            self.assertGreater(r, 240)
            self.assertGreater(g, 215)
            self.assertGreater(b, 225)

    def test_extreme_offsets_squish_and_flip_variants(self) -> None:
        sample = _make_sample_png()
        g_normal = render_petpet_gif(sample, GifParams())
        g_flip = render_petpet_gif(sample, GifParams(flip=True))
        g_hand = render_petpet_gif(sample, GifParams(flip_hand=True))
        g_extreme = render_petpet_gif(
            sample,
            GifParams(squish=3.0, scale=2.0, offset_x=-60, offset_y=-60, resolution=96),
        )
        self.assertNotEqual(g_normal, g_flip)
        self.assertNotEqual(g_normal, g_hand)
        self.assertTrue(g_extreme.startswith(b"GIF89a"))

    def test_animated_gif_input_and_invalid_input(self) -> None:
        anim = _make_sample_animated_gif()
        out = render_petpet_gif(anim, GifParams())
        self.assertTrue(out.startswith(b"GIF89a"))

        with self.assertRaises(RenderError):
            render_petpet_gif(b"not-an-image", GifParams())


class TestAvatarFetcherHelpers(unittest.IsolatedAsyncioTestCase):
    def test_validators(self) -> None:
        self.assertTrue(is_valid_qq("10001"))
        self.assertTrue(is_valid_qq("1234567890123"))
        self.assertFalse(is_valid_qq("012345"))
        self.assertFalse(is_valid_qq("123"))
        self.assertFalse(is_valid_qq("abcde"))

        png = _make_sample_png()
        self.assertTrue(looks_like_image(png))
        self.assertFalse(looks_like_image(b"<html>404</html>"))

    async def test_base64_component_and_qq_fallback_cache(self) -> None:
        png = _make_sample_png()
        b64 = base64.b64encode(png).decode("ascii")
        fetcher = AvatarFetcher(ttl_minutes=30, max_entries=2)
        try:
            comp = StubImage(file=f"base64://{b64}")
            extracted = await fetcher.extract_component_image(comp)
            self.assertEqual(extracted, png)

            # Simulate q1 failure + q2 success and cache hit on second call
            calls = []

            async def fake_fetch_url(url: str):
                calls.append(url)
                if "q1.qlogo.cn" in url:
                    return None
                return png

            fetcher.fetch_url = fake_fetch_url  # type: ignore[method-assign]
            first = await fetcher.fetch_qq_avatar("10001")
            second = await fetcher.fetch_qq_avatar("10001")
            self.assertEqual(first, png)
            self.assertEqual(second, png)
            self.assertEqual(len(calls), 2)  # q1 fail + q2 hit, second call served from cache
        finally:
            await fetcher.close()


class TestPetpetPluginEndToEnd(unittest.IsolatedAsyncioTestCase):
    def _make_plugin(self, config=None) -> PetpetPlugin:
        plugin = PetpetPlugin(Context(), AstrBotConfig(config or {}))
        sample_png = _make_sample_png()
        self.fetched_qqs = []

        async def fake_fetch_qq(qq: str):
            self.fetched_qqs.append(qq)
            return sample_png if qq != "999999999" else None

        plugin.fetcher.fetch_qq_avatar = fake_fetch_qq  # type: ignore[method-assign]
        return plugin

    @staticmethod
    async def _collect(agen):
        results = []
        async for item in agen:
            results.append(item)
        return results

    def test_command_aliases_zero_conflict(self) -> None:
        seen = set()
        for attr_name in dir(PetpetPlugin):
            attr = getattr(PetpetPlugin, attr_name)
            cmd_name = getattr(attr, "_cmd_name", None)
            if cmd_name is None:
                continue
            all_names = [cmd_name, *sorted(getattr(attr, "_cmd_aliases", set()))]
            for name in all_names:
                self.assertNotIn(name, seen, f"Duplicate command/alias: {name}")
                seen.add(name)
        self.assertTrue({"摸摸头", "摸头", "rua", "petpet", "摸摸头帮助"}.issubset(seen))

    async def test_at_target_and_cooldown_and_pure_gif(self) -> None:
        plugin = self._make_plugin({"general": {"cooldown_seconds": 10}})
        try:
            # 1. @target produces pure GIF (single Image component, no caption)
            ev = AstrMessageEvent(
                message_str="/摸摸头 @小明 快",
                chain=[Plain("/摸摸头 "), At(qq="222222", name="小明"), Plain(" 快")],
                sender_id="111111",
            )
            res = await self._collect(plugin.cmd_petpet(ev))
            self.assertEqual(len(res), 1)
            self.assertEqual(res[0]["type"], "chain")
            self.assertEqual(len(res[0]["components"]), 1)
            gif_bytes = res[0]["components"][0].raw_bytes
            self.assertTrue(gif_bytes.startswith(b"GIF89a"))
            self.assertEqual(self.fetched_qqs, ["222222"])
            with PILImage.open(BytesIO(gif_bytes)) as im:
                self.assertEqual(im.info.get("duration"), 30)

            # 2. Immediate repeat hits cooldown
            res2 = await self._collect(plugin.cmd_petpet(ev))
            self.assertEqual(res2[0]["type"], "plain")
            self.assertIn("秒后再摸", res2[0]["text"])
        finally:
            await plugin.terminate()

    async def test_pet_bot_vs_wakeup_bot_mention(self) -> None:
        plugin = self._make_plugin({"general": {"cooldown_seconds": 0}})
        try:
            # Post-command @bot -> pets the bot itself!
            ev_pet_bot = AstrMessageEvent(
                message_str="/摸摸头 @机器人",
                chain=[Plain("/摸摸头 "), At(qq="999999", name="机器人")],
                sender_id="111111",
                self_id="999999",
            )
            res = await self._collect(plugin.cmd_petpet(ev_pet_bot))
            self.assertEqual(res[0]["type"], "chain")
            self.assertEqual(self.fetched_qqs[-1], "999999")

            # Pre-command @bot + target @user -> pets user (not bot)
            ev_wake_and_target = AstrMessageEvent(
                message_str="/摸摸头 @小红",
                chain=[
                    At(qq="999999", name="机器人"),
                    Plain(" /摸摸头 "),
                    At(qq="333333", name="小红"),
                ],
                sender_id="111111",
                self_id="999999",
            )
            res2 = await self._collect(plugin.cmd_petpet(ev_wake_and_target))
            self.assertEqual(res2[0]["type"], "chain")
            self.assertEqual(self.fetched_qqs[-1], "333333")

            # Pre-command @bot only -> falls through to pet self!
            ev_wake_only = AstrMessageEvent(
                message_str="/摸摸头",
                chain=[At(qq="999999", name="机器人"), Plain(" /摸摸头")],
                sender_id="111111",
                self_id="999999",
            )
            res3 = await self._collect(plugin.cmd_petpet(ev_wake_only))
            self.assertEqual(res3[0]["type"], "chain")
            self.assertEqual(self.fetched_qqs[-1], "111111")
        finally:
            await plugin.terminate()

    async def test_attached_and_replied_image_and_reply_sender_priority(self) -> None:
        plugin = self._make_plugin(
            {
                "general": {"cooldown_seconds": 0},
                "reply": {"show_caption": True, "caption_template": "{sender}摸了摸{target}"},
            }
        )
        try:
            b64_img = base64.b64encode(_make_sample_png(color=(250, 200, 60, 255))).decode("ascii")

            # 1. Attached image takes highest priority over @target
            ev_img = AstrMessageEvent(
                message_str="/摸摸头 @小明",
                chain=[
                    Plain("/摸摸头 "),
                    At(qq="222222", name="小明"),
                    StubImage(file=f"base64://{b64_img}"),
                ],
                sender_id="111111",
                sender_name="小王",
            )
            res = await self._collect(plugin.cmd_petpet(ev_img))
            self.assertEqual(res[0]["type"], "chain")
            self.assertEqual(len(res[0]["components"]), 2)
            self.assertEqual(res[0]["components"][0].text, "小王摸了摸这张图")
            self.assertEqual(self.fetched_qqs, [])

            # 2. Replied image takes priority over reply sender & @target
            ev_reply_img = AstrMessageEvent(
                message_str="/摸摸头",
                chain=[
                    Reply(
                        sender_id="444444",
                        sender_nickname="阿强",
                        chain=[StubImage(file=f"base64://{b64_img}")],
                    ),
                    Plain("/摸摸头"),
                ],
                sender_id="111111",
            )
            res2 = await self._collect(plugin.cmd_petpet(ev_reply_img))
            self.assertEqual(res2[0]["type"], "chain")
            self.assertEqual(self.fetched_qqs, [])

            # 3. Reply to text message pets replied sender's avatar
            ev_reply_txt = AstrMessageEvent(
                message_str="/摸摸头",
                chain=[
                    Reply(sender_id="444444", sender_nickname="阿强", chain=[Plain("hello")]),
                    Plain("/摸摸头"),
                ],
                sender_id="111111",
                sender_name="小王",
            )
            res3 = await self._collect(plugin.cmd_petpet(ev_reply_txt))
            self.assertEqual(res3[0]["type"], "chain")
            self.assertEqual(res3[0]["components"][0].text, "小王摸了摸阿强")
            self.assertEqual(self.fetched_qqs, ["444444"])
        finally:
            await plugin.terminate()

    async def test_invalid_args_and_fetch_error_do_not_trigger_cooldown(self) -> None:
        plugin = self._make_plugin({"general": {"cooldown_seconds": 30}})
        try:
            ev_bad = AstrMessageEvent(message_str="/摸摸头 速度=9999", sender_id="555555")
            res_bad = await self._collect(plugin.cmd_petpet(ev_bad))
            self.assertEqual(res_bad[0]["type"], "plain")
            self.assertIn("参数有误", res_bad[0]["text"])
            self.assertEqual(plugin._cooldowns, {})

            ev_fail = AstrMessageEvent(message_str="/摸摸头 999999999", sender_id="555555")
            res_fail = await self._collect(plugin.cmd_petpet(ev_fail))
            self.assertEqual(res_fail[0]["type"], "plain")
            self.assertIn("获取目标头像失败", res_fail[0]["text"])
            self.assertEqual(plugin._cooldowns, {})

            # Help does not consume cooldown
            ev_help = AstrMessageEvent(message_str="/摸摸头 帮助", sender_id="555555")
            res_help = await self._collect(plugin.cmd_petpet(ev_help))
            self.assertIn("摸摸头生成器", res_help[0]["text"])
            self.assertEqual(plugin._cooldowns, {})

            # Help command directly
            res_help2 = await self._collect(plugin.cmd_petpet_help(ev_help))
            self.assertIn("/摸摸头", res_help2[0]["text"])
        finally:
            await plugin.terminate()

    async def test_disabled_plugin_and_terminate_cleanup(self) -> None:
        plugin = self._make_plugin({"general": {"enabled": False}})
        ev = AstrMessageEvent(message_str="/摸摸头", sender_id="666666")
        res = await self._collect(plugin.cmd_petpet(ev))
        self.assertEqual(res[0]["type"], "plain")
        self.assertIn("关闭", res[0]["text"])
        plugin._cooldowns["k"] = 999999.0
        await plugin.terminate()
        self.assertEqual(plugin._cooldowns, {})


if __name__ == "__main__":
    unittest.main()
