"""Private stdio connection for a local desktop dock. No sockets or playback sampling."""
import asyncio
import json
import sys

from .. import player
from ..errors import CliError
from . import actions
from .memory import Memory
from .taste import BY_KEY, build


class Dock:
    def __init__(self, memory):
        self.memory = memory
        self.offset = 0

    async def dispatch(self, request):
        action = request.get("action")
        if action == "pick":
            plays, choices, discoveries = self.memory.read_all()
            _, picks, _ = build(plays, choices, self.memory.clock(), discoveries)
            picks = [s for s in picks if s["key"] != request.get("key")]
            if not picks:
                return {"notice": "暂时没有其他推荐。"}
            song = picks[self.offset % len(picks)]
            self.offset += 1
            return {"suggestion": "唱片架推荐《{}》 · {}，尚未播放。".format(song["title"], song["artist"])}
        if action not in ("now", "prev", "next", "play", "pause", "heart"):
            return {"error": "未知操作"}
        state = await actions.current()
        key = state["key"]
        if action != "now" and request.get("key") != key:
            return {"notice": "已经换歌，请确认后重试。"}
        if action in player.CONTROL:
            from ..engines.guard import guard_real_playback, playback_mutex
            guard_real_playback(engine_id="qqmusic")
            with playback_mutex("qqmusic"):
                await player.control(action)
            return {"refresh": True}
        if action == "heart":
            self.memory.react([BY_KEY.get(key, state)], "like" if request.get("liked") is True else "reset")
        liked = self.memory.liked(key)
        return {"track": {
            "key": key, "title": state["title"], "artist": state["artist"],
            "album": state.get("album", ""), "playing": state["status"] == "playing",
            "elapsed": state["position_ms"] / 1000, "duration": state["end_ms"] / 1000,
            "liked": liked, "controls": state["controls"],
        }}


async def serve():
    dock = Dock(Memory())
    for raw in sys.stdin.buffer:
        try:
            request = json.loads(raw)
            answer = await dock.dispatch(request)
        except CliError as exc:
            answer = {"error": exc.message}
        except Exception:
            answer = {"error": "暂时无法读取音乐状态"}
        print(json.dumps(answer, ensure_ascii=True), flush=True)


if __name__ == "__main__":
    asyncio.run(serve())
