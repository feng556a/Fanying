"""An opt-in Windows music folder. File paths are never accepted from HTTP or returned to clients."""

import ctypes
import hashlib
import os
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from ..errors import CliError
from .memory import invalid, track

MAX_FILES = 10000


class WindowsAudio:
    """Keep all MCI device calls on one thread, including close and error cleanup."""

    def __init__(self):
        self.device = None
        self.worker = ThreadPoolExecutor(1, "local-audio")

    def _send(self, command):
        if self.device is None:
            self.device = ctypes.WinDLL("winmm.dll").mciSendStringW
            self.device.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_uint, ctypes.c_void_p]
            self.device.restype = ctypes.c_uint
        result = ctypes.create_unicode_buffer(256)
        if self.device(command, result, len(result), None):
            raise CliError("PLAYER_CONTROL_UNAVAILABLE", message="无法播放此文件，请检查文件或音频设备",
                           hint="尝试标准 PCM WAV 或 MP3 文件")
        return result.value

    def send(self, command):
        return self.worker.submit(self._send, command).result()

    def open(self, path):
        kind = "waveaudio" if path.suffix.lower() == ".wav" else "mpegvideo"
        self.send(f'open "{path}" type {kind} alias fanying')
        try:
            self.send("set fanying time format milliseconds")
            self.send("play fanying")
        except Exception:
            self.close()
            raise

    def state(self):
        return (self.send("status fanying mode"), int(self.send("status fanying position")),
                int(self.send("status fanying length")))

    def control(self, operation):
        self.send({"play": "play fanying", "pause": "pause fanying", "restart": "play fanying from 0"}[operation])

    def close(self):
        self.send("close fanying")

    def shutdown(self):
        self.worker.shutdown()


class LocalLibrary:
    """One explicitly selected directory, a stable queue, opaque references and no network lookups."""

    def __init__(self, root=None, backend=None):
        self.audio = backend or WindowsAudio()
        self.lock = threading.RLock()
        self.index = {}
        self.root = None
        self.selected = None
        self.truncated = False
        if root:
            self.scan(Path(root))

    def scan(self, root):
        if not root.is_absolute() or str(root).startswith(("\\\\", "//")):
            invalid("请选择本机音乐文件夹")
        root = root.resolve(strict=True)
        if not root.is_dir() or not root.name or str(root).startswith(("\\\\", "//")):
            invalid("请选择一个本地子目录")
        index = {}
        truncated = False
        for base, folders, files in os.walk(root, followlinks=False):
            base = Path(base)
            folders[:] = sorted(n for n in folders if not n.startswith(".")
                                and not (base / n).is_symlink() and not (base / n).is_junction())
            for name in sorted(files, key=str.casefold):
                path = base / name
                if path.suffix.lower() not in {".mp3", ".wav"} or path.is_symlink() or not path.is_file():
                    continue
                if len(index) >= MAX_FILES:
                    truncated = True
                    break
                identity = hashlib.sha256(os.path.normcase(str(path)).encode("utf-8")).hexdigest()
                artist, sep, title = path.stem.partition(" - ")
                try:
                    song = track(dict(title=(title if sep else artist)[:180],
                                      artist=(artist if sep else "本地音乐")[:180], album=base.name[:180]))
                except CliError:
                    continue
                index[identity] = (path, song)
            if truncated:
                break
        with self.lock:
            self.stop()
            self.root, self.index, self.truncated = root, index, truncated

    def search(self, query=""):
        if not isinstance(query, str) or len(query) > 120:
            invalid("请输入歌名或歌手")
        with self.lock:
            terms = query.casefold().split()
            items = [dict(song, key=key, ref="local:track:" + key)
                     for key, (_, song) in self.index.items()
                     if all(t in " ".join(song[k] for k in ("title", "artist", "album")).casefold() for t in terms)]
            return dict(items=items[:200], total=len(items), truncated=self.truncated)

    def stop(self):
        with self.lock:
            if self.selected is not None:
                self.selected = None
                self.audio.close()

    def close(self):
        try:
            self.stop()
        finally:
            self.audio.shutdown()

    def play(self, key):
        with self.lock:
            if not isinstance(key, str) or key not in self.index:
                invalid("请从当前本地曲库选一首歌")
            path = self.index[key][0]
            if (not path.is_file() or path.resolve() != path or not path.is_relative_to(self.root)
                    or '"' in str(path)):
                invalid("歌曲已移动，请重新选择目录")
            self.stop()
            self.audio.open(path)
            self.selected = key
            return self.now()

    def now(self):
        with self.lock:
            if self.selected is None:
                raise CliError("PLAYER_NO_SESSION", message="请先选择音乐文件夹和歌曲")
            mode, pos, end = self.audio.state()
            return dict(self.index[self.selected][1], status=mode, position_ms=pos, end_ms=end,
                        engine="local", ref="local:track:" + self.selected,
                        controls={"play": True, "pause": True, "next": True, "prev": True})

    def control(self, action):
        with self.lock:
            if not self.index:
                invalid("请先选择含 MP3 或 WAV 的文件夹")
            if self.selected is None:
                if action not in ("play", "toggle"):
                    invalid("请先播放一首本地歌曲")
                return self.play(next(iter(self.index)))
            if action in ("next", "prev"):
                order = list(self.index)
                target = order.index(self.selected) + (1 if action == "next" else -1)
                return self.play(order[target % len(order)])
            if action not in ("play", "pause", "toggle"):
                invalid("不支持此播放操作")
            state = self.now()
            playing = state["status"] == "playing"
            if action == "toggle":
                action = "pause" if playing else "play"
            if (action == "play") != playing:
                self.audio.control("restart" if action == "play" and state["status"] == "stopped" else action)
            return self.now()

    def advance(self):
        with self.lock:
            if not self.selected:
                return
            mode, pos, end = self.audio.state()
            if mode == "stopped" and end and pos >= end - 80:
                order = list(self.index)
                n = order.index(self.selected) + 1
                if n < len(order):
                    self.play(order[n])
