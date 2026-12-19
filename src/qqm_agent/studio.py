"""Reference metadata and tentative lyric structure, without audio."""

import re
from statistics import median

from .bgm import royalty_free_strategy, text

LICENSE = "reference_only"
STAMP = re.compile(r"\[([0-9]{1,3}):([0-5][0-9])(?:[.:]([0-9]{1,3}))?\]")
OFFSET = re.compile(r"\[offset:([+-]?[0-9]{1,8})\]", re.IGNORECASE)


def timed_lyrics(lrc: str) -> list[tuple[int, str]]:
    offset = OFFSET.search(lrc)
    correction_ms = int(offset[1]) if offset else 0
    lines = {}
    for line in lrc.splitlines():
        text = " ".join(STAMP.sub("", line).strip().split()).casefold()
        if not text:
            continue
        for stamp in STAMP.finditer(line):
            ms = ((int(stamp[1]) * 60 + int(stamp[2])) * 1000) + int((stamp[3] or "").ljust(3, "0"))
            lines[max(0, ms + correction_ms)] = text
    return sorted(lines.items())


def chorus(lrc: str) -> dict:
    return repeated_lines(timed_lyrics(lrc))


def repeated_lines(ordered: list[tuple[int, str]]) -> dict:
    first_seen = {}
    candidates = []
    for i in range(len(ordered) - 2):
        segment = ordered[i:i + 3]
        phrase = tuple(text for _, text in segment)
        start = segment[0][0]
        original = first_seen.setdefault(phrase, start)
        if start - original < 15_000:
            continue
        if candidates and start <= candidates[-1]["last_line_ms"]:
            continue
        candidates.append({"start_ms": start, "last_line_ms": segment[-1][0], "first_occurrence_ms": original})
        if len(candidates) == 5:
            break
    return {
        "source_license": LICENSE,
        "publish_allowed": False,
        "basis": "repeated_lrc_lines",
        "timed_line_count": len(ordered),
        "candidates": candidates,
    }


def track_reference(track: dict) -> dict:
    return {name: track[name] for name in ("songid", "songmid", "title", "artists", "duration_seconds", "rights", "url")}


def comment_reference(data: dict) -> dict:
    return {
        "read_count": len(data["items"]),
        "has_more": data["has_more"],
        "highlights": [
            {"text": text(item["content"], 120), "likes": item.get("praise_num")}
            for item in data["items"][:3] if isinstance(item.get("content"), str)
        ],
        "basis": "public_hot_comments",
    }


def marker(kind: str, ms: int) -> dict:
    return {"kind": kind, "ms": ms, "label": f"{ms // 60_000:02d}:{(ms // 1000) % 60:02d}.{(ms // 100) % 10}"}


def pacing(duration: int | None, lines, analysis) -> tuple[dict, list[dict]]:
    end = duration * 1000 if duration is not None else None
    timestamps = [ms for ms, _ in lines if end is None or ms <= end] if lines is not None else None
    count = len(timestamps) if timestamps is not None else None
    first = timestamps[0] if timestamps else None
    last = timestamps[-1] if timestamps else None
    hints = {
        "basis": "catalog_duration_and_lrc_timestamps" if lines is not None else "catalog_duration",
        "duration_seconds": duration,
        "timed_line_count": count,
        "lyric_lines_per_minute": round(count * 60 / duration, 2) if count is not None and duration else None,
        "first_timed_line_ms": first,
        "last_timed_line_ms": last,
        "repeat_candidates": len(analysis["candidates"]) if analysis else None,
    }
    marks = set()
    if timestamps:
        marks.update(((first, "first_timed_line"), (last, "last_timed_line")))
        for candidate in analysis["candidates"]:
            if end is None or candidate["last_line_ms"] <= end:
                marks.add((candidate["first_occurrence_ms"], "first_occurrence_of_repeat"))
                marks.add((candidate["start_ms"], "repeated_lyric_candidate"))
    return hints, [marker(kind, ms) for ms, kind in sorted(marks)]


def brief(track: dict, analysis: dict | None = None, *, lrc=None, comments=None, manifest=None, missing=None) -> dict:
    times = timed_lyrics(lrc) if lrc is not None else None
    if times is not None:
        analysis = repeated_lines(times)
    hints, markers = pacing(track["duration_seconds"], times, analysis)
    return {
        "source_license": LICENSE,
        "publish_allowed": False,
        "track": track_reference(track),
        "bpm": track["bpm"],
        "bpm_basis": "catalog" if track["bpm"] is not None else None,
        "chorus": analysis,
        "pacing_hints": hints,
        "comments_reference": comments,
        "unavailable_references": missing or {},
        "mix_reference": {
            "basis": "制片室旁白避让参考模板",
            "bgm_starting_db": -16,
            "listening_measured": False,
            "guidance": "把 -16 dB 当配乐起点，旁白进来时留出清晰度。以成片实听调整增益与段落。",
        },
        "safe_bgm_strategy": {
            "track_a_royalty_free": royalty_free_strategy(track, manifest),
            "track_b_official_library": {
                "timeline_markers": markers,
                "guidance": "导出无配乐剪辑，投稿时从 B 站或必剪官方授权曲库选曲。用时间标记对齐章节，再核对所选曲目的授权范围。",
                "marker_basis": "LRC 行时间与重复歌词候选",
            },
        },
        "use": "用于配乐需求和剪辑标记。成片音源需从有明确授权的渠道获取。",
    }


def distribution(tracks: list[dict], key: str, intervals: tuple[int, int]) -> dict:
    values = [track[key] for track in tracks if track.get(key) is not None]
    low, high = intervals
    return {
        "known": len(values),
        "missing": len(tracks) - len(values),
        "min": min(values) if values else None,
        "median": median(values) if values else None,
        "max": max(values) if values else None,
        "bins": [
            {"from": 0, "to_exclusive": low, "count": sum(value < low for value in values)},
            {"from": low, "to_exclusive": high, "count": sum(low <= value < high for value in values)},
            {"from": high, "to_exclusive": None, "count": sum(value >= high for value in values)},
        ],
    }


def brief_playlist(data: dict) -> dict:
    tracks = [{**track_reference(track), "bpm": track["bpm"], "bpm_basis": "catalog" if track["bpm"] is not None else None}
              for track in data["items"]]
    return {
        "source_license": LICENSE,
        "publish_allowed": False,
        "playlist": data["playlist"],
        "total": data["total"],
        "has_more": data["has_more"],
        "unavailable_count": data["unavailable_count"],
        "tracks": tracks,
        "duration_seconds_distribution": distribution(tracks, "duration_seconds", (120, 240)),
        "bpm_distribution": distribution(tracks, "bpm", (80, 120)),
    }
