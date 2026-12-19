"""Optional Windows acceptance test. Requires an audio device. Plays digital silence only."""

import argparse
import json
import os
import subprocess
import time
import wave
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory


def check(install: Path, work: Path, mp3: bool):
    env = {**os.environ, "LOCALAPPDATA": str(work), "TEMP": str(work), "TMP": str(work),
           "QQM_CACHE_DIR": str(work / "cache"), "PYTHONPATH": "", "QQM_ENGINE": "local"}
    options = dict(cwd=work, env=env, creationflags=subprocess.CREATE_NO_WINDOW)
    music = work / "临时 音乐库"
    music.mkdir()
    wav = music / "示例 - 测试曲.wav"
    with wave.open(str(wav), "wb") as stream:
        stream.setparams((1, 2, 44100, 0, "NONE", ""))
        stream.writeframes(bytes(44100 * 2 * 30))
    if mp3:
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", wav, "-c:a", "libmp3lame",
                        music / "示例 - 第二首.mp3"], check=True, timeout=30, **options)
    cli = install / "app" / "qqm.exe"
    python = install / "app" / "runtime" / "python.exe"

    def command(*args, expect=None):
        p = subprocess.run([cli, *args, "--engine", "local"], capture_output=True, timeout=15, **options)
        body = json.loads(p.stdout)
        if expect:
            if not p.returncode or expect not in p.stdout.decode("utf-8"):
                raise RuntimeError(f"Expected {expect} from {args[0]}")
            return
        if p.returncode or not body.get("ok"):
            raise RuntimeError(f"{args[0]} failed: {body.get('error', {}).get('code')}")
        return body["data"]

    @contextmanager
    def engine(name):
        host = subprocess.Popen([python, "-I", "-X", "utf8", "-B", "-m", "qqm_agent.companion.desktop_host",
                                 "--engine", name], stdin=subprocess.PIPE, stdout=subprocess.PIPE, **options)
        try:
            if not json.loads(host.stdout.readline())["ok"]:
                raise RuntimeError("Host failed to start")
            yield host
        finally:
            host.stdin.close()
            try:
                host.wait(timeout=10)
            except subprocess.TimeoutExpired:
                host.kill()
                host.wait()
                raise
            finally:
                host.stdout.close()
            if host.returncode:
                raise RuntimeError("Host did not exit cleanly")

    with engine("local") as host:
        host.stdin.write((json.dumps({"op": "folder", "path": str(music)}) + "\n").encode("ascii"))
        host.stdin.flush()
        count = 2 if mp3 else 1
        if json.loads(host.stdout.readline())["count"] != count:
            raise RuntimeError("Wrong number of files indexed")
        if command("engine", "status")["probe"]["state"] != "ready":
            raise RuntimeError("The idle player must still accept playback")
        songs = command("search", "示例")["items"]
        if len(songs) != count:
            raise RuntimeError("Wrong number of tracks returned")
        for song in songs:
            uri = song["ref"]["uri"]
            if not uri.startswith("local:track:") or command("play", uri)["status"] != "playing_verified":
                raise RuntimeError("Local playback was not verified")
            time.sleep(0.35)
            now = command("now")
            if now["ref"]["uri"] != uri or now["position_ms"] <= 0:
                raise RuntimeError("The expected track did not progress")
            if command("pause")["status"] != "paused" or command("toggle")["status"] != "playing":
                raise RuntimeError("Pause or resume failed")
        if mp3 and command("next")["title"] != songs[0]["title"]:
            raise RuntimeError("Could not cycle the local queue")
    with engine("demo"):
        command("play", uri, expect="ENGINE_DEMO_BLOCKED")
    print(f"PASS installed CLI, loopback, MCI ({count} formats), pause, resume and demo guard")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("install", type=Path, help="Folder containing the installed Fanying.exe")
    parser.add_argument("--mp3", action="store_true", help="Also synthesize an MP3 using ffmpeg on PATH")
    args = parser.parse_args()
    with TemporaryDirectory(prefix="fanying-audio-") as folder:
        check(args.install.resolve(strict=True), Path(folder), args.mp3)
