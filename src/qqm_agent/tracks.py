"""Track identity and official QQ Music page links."""

import re
from dataclasses import dataclass

from .errors import CliError

RIGHTS = "personal_streaming_only"
MID_PATTERN = re.compile(r"[A-Za-z0-9]{14}", re.ASCII)
ID_PATTERN = re.compile(r"[0-9]{1,19}", re.ASCII)


@dataclass(frozen=True)
class TrackRef:
    kind: str
    value: str | int

    @property
    def key(self) -> str:
        return f"{self.kind}:{self.value}"


def valid_mid(raw: object) -> bool:
    return isinstance(raw, str) and bool(MID_PATTERN.fullmatch(raw))


def track_ref(raw: str) -> TrackRef:
    value = raw.strip()
    prefix, delimiter, payload = value.partition(":")
    kind = prefix.lower() if delimiter else ""
    if delimiter:
        value = payload
    if kind in ("", "id") and ID_PATTERN.fullmatch(value):
        number = int(value)
        if 0 < number < 2**63:
            return TrackRef("id", number)
        raise CliError("INVALID_ARGUMENT", message="数字歌曲 ID 须为正整数且在 64 位范围内")
    if kind in ("", "mid") and valid_mid(value):
        return TrackRef("mid", value)
    raise CliError("INVALID_ARGUMENT", message="歌曲参数须为正整数 ID、14 位 MID、id:数字或 mid:MID")


def song_page(mid: str) -> str:
    if not valid_mid(mid):
        raise CliError("INVALID_ARGUMENT", message="歌曲 MID 须为 14 位 ASCII 字母或数字")
    return f"https://y.qq.com/n/ryqq/songDetail/{mid}"


def clean_query(value: str) -> str:
    query = value.strip()
    if not query or len(query) > 120 or any(ord(char) < 32 for char in query):
        raise CliError("INVALID_ARGUMENT", message="搜索词须为 1–120 个字符且不含控制字符")
    return query
