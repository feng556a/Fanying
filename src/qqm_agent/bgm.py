"""Read the existing local CC0 manifest and prepare license-filtered searches."""

import json
import math
import re
from pathlib import Path

from .errors import CliError

DEFAULT_MANIFEST = Path.home() / ".dsh" / "one-click-video" / "bgm" / "manifest.json"
LICENSES = {"cc0", "cc0-1.0", "cc0 1.0", "cc0 1.0 universal"}
AUDIO_SUFFIXES = {".mp3", ".wav", ".ogg", ".flac", ".m4a", ".aac"}
KEYWORDS = {
    "piano": ("piano", "钢琴"),
    "ambient": ("ambient", "氛围", "冥想"),
    "acoustic guitar": ("acoustic guitar", "木吉他"),
    "electronic": ("electronic", "synth", "电子"),
    "orchestral": ("orchestral", "交响", "管弦"),
    "lo-fi": ("lo-fi", "lofi"),
    "jazz": ("jazz", "爵士"),
    "upbeat": ("upbeat", "轻快"),
}


def text(value, limit=180):
    return " ".join(value.split())[:limit] if isinstance(value, str) else ""


def positive(value):
    return value if type(value) in (int, float) and 0 < value < 1_000_000 and math.isfinite(value) else None


def reference_keywords(track: dict) -> list[str]:
    tags = track.get("tags")
    names = [track.get("title"), track.get("album"), *(tags if isinstance(tags, list) else [])]
    metadata = " ".join(text(name).casefold() for name in names)
    return [word for word, terms in KEYWORDS.items() if any(term in metadata for term in terms)]


def cc0_candidates(path: Path, bpm: int | None, keywords: list[str]) -> tuple[str, list[dict]]:
    try:
        with path.open(encoding="utf-8-sig") as stream:
            source = stream.read(1_000_001)
        if len(source) > 1_000_000:
            raise ValueError
        rows = json.loads(source)
        if not isinstance(rows, list):
            raise ValueError
    except FileNotFoundError:
        return "missing", []
    except (OSError, ValueError, RecursionError):
        raise CliError("MANIFEST_INVALID") from None

    candidates = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        label = text(row.get("license"))
        license_name = re.split(r"[(（]", label, maxsplit=1)[0].strip().casefold()
        if license_name not in LICENSES or re.search(r"non.?commercial|no commercial|禁止商用|不可商用", label, re.I):
            continue
        filename = row.get("file")
        if not isinstance(filename, str) or not filename or "\x00" in filename:
            continue
        audio = path.parent / filename
        if audio.suffix.lower() not in AUDIO_SUFFIXES:
            continue
        tags = row.get("tags")
        try:
            available = not audio.drive.startswith("\\\\") and audio.is_file()
        except OSError:
            available = False
        candidates.append({
            "file": str(audio.absolute()),
            "file_available": available,
            "title": text(row.get("title")) or audio.stem,
            "tags": [tag for value in tags[:12] if (tag := text(value, 40))] if isinstance(tags, list) else [],
            "bpm": positive(row.get("bpm")),
            "seconds": positive(row.get("seconds")),
            "license": "CC0-1.0",
            "manifest_license": label,
            "source": text(row.get("source"), 400),
        })

    def relevance(entry: dict):
        matches = len(set(keywords).intersection(tag.casefold() for tag in entry["tags"]))
        distance = abs(bpm - entry["bpm"]) if bpm and entry["bpm"] else math.inf
        return (not entry["file_available"], -matches, distance)

    return "loaded", sorted(candidates, key=relevance)[:10]


def royalty_free_strategy(track: dict, path: Path | None = None) -> dict:
    manifest = DEFAULT_MANIFEST if path is None else path
    words = reference_keywords(track)
    primary = " ".join(words[:2]) if words else "instrumental"
    state, candidates = cc0_candidates(manifest, track.get("bpm"), words)
    return {
        "freesound_queries": [primary + " background music loop no vocals", primary + " underscore seamless loop"],
        "license_filter": "CC0-1.0",
        "query_basis": "title_album_and_metadata_keywords" if words else "general_underscoring",
        "manifest_state": state,
        "local_cc0_candidates": candidates,
        "license_basis": "本机清单中的许可声明。成片用音前核对素材来源、对应许可与适用范围。",
    }
