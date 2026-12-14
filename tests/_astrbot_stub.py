"""Offline AstrBot API stub for unit testing without AstrBot runtime installed."""
from dataclasses import dataclass, field
import sys
import types
from typing import Any, List, Optional, Set


class _DummyLogger:
    def __init__(self) -> None:
        self.records: List[tuple] = []

    def debug(self, msg: Any, *args: Any, **kwargs: Any) -> None:
        self.records.append(("debug", str(msg)))

    def info(self, msg: Any, *args: Any, **kwargs: Any) -> None:
        self.records.append(("info", str(msg)))

    def warning(self, msg: Any, *args: Any, **kwargs: Any) -> None:
        self.records.append(("warning", str(msg)))

    def error(self, msg: Any, *args: Any, **kwargs: Any) -> None:
        self.records.append(("error", str(msg)))


class AstrBotConfig(dict):
    pass


@dataclass
class Plain:
    text: str = ""


@dataclass
class At:
    qq: str = ""
    name: str = ""


@dataclass
class Image:
    file: str = ""
    url: str = ""
    raw_bytes: Optional[bytes] = None

    @classmethod
    def fromBytes(cls, data: bytes) -> "Image":
        return cls(raw_bytes=data)


@dataclass
class Reply:
    id: str = ""
    sender_id: str = ""
    sender_nickname: str = ""
    chain: List[Any] = field(default_factory=list)


@dataclass
class _MessageObj:
    message: List[Any] = field(default_factory=list)


class AstrMessageEvent:
    def __init__(
        self,
        message_str: str = "",
        chain: Optional[List[Any]] = None,
        sender_id: str = "100001",
        sender_name: str = "测试用户",
        self_id: str = "999999",
        unified_msg_origin: str = "aiocqhttp:GroupMessage:888888",
    ) -> None:
        self._message_str = message_str
        self.message_obj = _MessageObj(message=list(chain or [Plain(message_str)]))
        self._sender_id = sender_id
        self._sender_name = sender_name
        self._self_id = self_id
        self.unified_msg_origin = unified_msg_origin

    def get_message_str(self) -> str:
        return self._message_str

    def get_sender_id(self) -> str:
        return self._sender_id

    def get_sender_name(self) -> str:
        return self._sender_name

    def get_self_id(self) -> str:
        return self._self_id

    def plain_result(self, text: str) -> dict:
        return {"type": "plain", "text": text}

    def chain_result(self, components: List[Any]) -> dict:
        return {"type": "chain", "components": list(components)}


class _Filter:
    @staticmethod
    def command(name: str, alias: Optional[Set[str]] = None):
        def decorator(fn):
            fn._cmd_name = name
            fn._cmd_aliases = set(alias or ())
            return fn

        return decorator


class Context:
    pass


class Star:
    def __init__(self, context: Optional[Context] = None) -> None:
        self.context = context


def install_stub() -> _DummyLogger:
    """Install stub modules into sys.modules for offline imports."""
    dummy_logger = _DummyLogger()

    astrbot_mod = types.ModuleType("astrbot")
    api_mod = types.ModuleType("astrbot.api")
    api_mod.logger = dummy_logger
    api_mod.AstrBotConfig = AstrBotConfig

    event_mod = types.ModuleType("astrbot.api.event")
    event_mod.AstrMessageEvent = AstrMessageEvent
    event_mod.filter = _Filter

    mc_mod = types.ModuleType("astrbot.api.message_components")
    mc_mod.Image = Image
    mc_mod.Plain = Plain
    mc_mod.At = At
    mc_mod.Reply = Reply

    star_mod = types.ModuleType("astrbot.api.star")
    star_mod.Context = Context
    star_mod.Star = Star

    sys.modules["astrbot"] = astrbot_mod
    sys.modules["astrbot.api"] = api_mod
    sys.modules["astrbot.api.event"] = event_mod
    sys.modules["astrbot.api.message_components"] = mc_mod
    sys.modules["astrbot.api.star"] = star_mod
    return dummy_logger
