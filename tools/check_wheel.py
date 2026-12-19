"""Smoke-test only the installed wheel, without the checkout, network or personal data."""

import json
import os
import subprocess
import sys
import venv
from pathlib import Path
from tempfile import TemporaryDirectory


def check(wheel: Path) -> None:
    with TemporaryDirectory(prefix="qqm-smoke-", dir=wheel.parent) as tmp:
        root = Path(tmp)
        target = root / "env"
        venv.EnvBuilder(with_pip=False).create(target)
        scripts = target / ("Scripts" if os.name == "nt" else "bin")
        env = {**os.environ, "PYTHONUTF8": "1", "PYTHONNOUSERSITE": "1",
               "LOCALAPPDATA": str(root / "private"), "QQM_CACHE_DIR": str(root / "cache")}
        env.pop("PYTHONPATH", None)
        env.pop("PYTHONHOME", None)
        subprocess.run(
            [sys.executable, "-m", "pip", "--python", str(target), "install",
             "--no-index", "--no-deps", "--no-cache-dir", str(wheel)],
            cwd=root, env=env, check=True, timeout=90,
        )

        def run(script: str, *args: str, stdin: bytes = b"") -> dict:
            command = scripts / (script + ".exe" if os.name == "nt" else script)
            proc = subprocess.run([command, *args], cwd=root, env=env, input=stdin,
                                  capture_output=True, timeout=20, check=True)
            if len(proc.stdout.splitlines()) != 1 or proc.stderr:
                raise ValueError(f"Unexpected output from {script}")
            return json.loads(proc.stdout.decode("utf-8"))

        version = run("qqm", "--version")["data"]["version"]
        if version != wheel.name.split("-")[1]:
            raise ValueError("Installed CLI version differs from package metadata")
        if not run("qqm", "companion", "shelf")["data"]["items"]:
            raise ValueError("Missing starter shelf")
        handoff = run("qqm", "player", "play", "0039MnYb0qxYhV")["data"]
        if handoff["status"] != "link_ready" or handoff["played"] is not False:
            raise ValueError("Unexpected playback handoff")
        handshake = run("qqm", "mcp", stdin=b'{"jsonrpc":"2.0","id":1,"method":"initialize"}\n')
        if handshake["result"]["serverInfo"]["version"] != version:
            raise ValueError("Incorrect MCP version")
        # Never print ready data. It contains the private loopback URL for this process.
        for mode in ((), ("--demo",)):
            room = run("qqm-companion", *mode, "--no-browser", "--print-ready-json", "--idle-seconds", "1")
            if (not room["ok"] or room["demo"] is not bool(mode) or room["version"] != version
                    or not room["host"].startswith("127.0.0.1:")):
                raise ValueError("Companion startup check failed")
        if (root / "private" / "qqmusic-agent").exists() or (root / "cache").exists():
            raise ValueError("Unexpected persistent writes during offline smoke test")
        print(f"Offline wheel checks passed for {version}")


if __name__ == "__main__":
    check(Path(sys.argv[1]).resolve(strict=True))
