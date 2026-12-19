"""Build the Python wheel, Aurabot extension and public source from one clean snapshot."""

import hashlib
import os
import re
import shutil
import subprocess
import sys
from email.parser import BytesParser
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist"
MANIFEST = "tools/release-files.txt"
MODULE = "aurabot-module/qq-music/"
LICENSE = "GPL-3.0-or-later"


def public_files(root: Path) -> list[str]:
    """Require an explicit, portable path for every input. Never walk a private workspace."""
    entries = (root / MANIFEST).read_text(encoding="utf-8").splitlines()
    files = []
    for name in entries:
        if not name or name.startswith("#"):
            continue
        rel = PurePosixPath(name)
        if (not rel.parts or name != rel.as_posix() or rel.is_absolute()
                or "\\" in name or ":" in name or ".." in rel.parts):
            raise ValueError(f"Invalid release path: {name}")
        path = root / name
        if path.resolve() != path or not path.is_file():
            raise ValueError(f"Missing or redirected release input: {name}")
        files.append(name)
    if len(files) != len({name.casefold() for name in files}):
        raise ValueError("Duplicate path in release manifest")
    return sorted(files)


def archive(destination: Path, entries: dict[str, Path]) -> None:
    with ZipFile(destination, "w") as out:
        for name, path in sorted(entries.items()):
            info = ZipInfo(name)  # Stable timestamps and modes regardless of checkout time.
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            out.writestr(info, path.read_bytes(), compress_type=ZIP_DEFLATED)
    with ZipFile(destination) as check:
        if check.testzip() is not None or check.namelist() != sorted(entries):
            raise ValueError(f"Invalid archive: {destination.name}")


def build_wheel(snapshot: Path, files: list[str], output: Path) -> tuple[Path, str]:
    subprocess.run(
        [sys.executable, "-m", "pip", "wheel", "--no-index", "--no-build-isolation",
         "--no-deps", "--no-cache-dir", "--wheel-dir", str(output), "."],
        cwd=snapshot, env={**os.environ, "SOURCE_DATE_EPOCH": "315532800"}, check=True,
    )
    wheel, = output.glob("*.whl")
    expected = {name.removeprefix("src/") for name in files if name.startswith("src/")}
    with ZipFile(wheel) as z:
        metadata, = (name for name in z.namelist() if name.endswith(".dist-info/METADATA"))
        dist, _ = metadata.split("/")
        meta = BytesParser().parsebytes(z.read(metadata))
        version = meta["Version"]
        if (meta["Name"] != "qqmusic-agent" or meta["License-Expression"] != LICENSE
                or wheel.name != f"qqmusic_agent-{version}-py3-none-any.whl"):
            raise ValueError("Unexpected distribution metadata")
        if z.read(f"{dist}/licenses/LICENSE") != (snapshot / "LICENSE").read_bytes():
            raise ValueError("Missing or modified wheel license")
        allowed = expected | {f"{dist}/{name}" for name in (
            "METADATA", "WHEEL", "RECORD", "top_level.txt", "entry_points.txt", "licenses/LICENSE",
        )}
        actual = set(z.namelist())
        if (actual != allowed or len(actual) != len(z.namelist()) or z.testzip() is not None):
            raise ValueError(f"Unexpected wheel contents: {sorted(actual ^ allowed)}")
        for name in expected:
            if z.read(name) != (snapshot / "src" / name).read_bytes():
                raise ValueError(f"Wheel does not match source: {name}")
    return wheel, version


def build_plugin(snapshot: Path, files: list[str], output: Path) -> Path:
    main = (snapshot / MODULE / "index.mjs").read_text(encoding="utf-8")
    match = re.search(r"""^const VERSION = ['"](\d+\.\d+\.\d+)['"]""", main, re.MULTILINE)
    if not match:
        raise ValueError("Missing Aurabot module version")
    plugin = output / f"qq-music-{match[1]}-aurabot.zip"
    entries = {
        "qq-music/" + name.removeprefix(MODULE): snapshot / name
        for name in files if name.startswith(MODULE) and not name.startswith(MODULE + "test/")
    }
    entries["qq-music/LICENSE"] = snapshot / "LICENSE"
    for doc in ("companion.md", "harness-adapters.md", "cli.md", "engines.md", "desktop.md"):
        entries["qq-music/" + doc] = snapshot / "docs" / doc
    archive(plugin, entries)
    return plugin


def package(root: Path = ROOT, dist: Path = DIST) -> None:
    files = public_files(root)
    dist.mkdir(exist_ok=True, parents=True)
    with TemporaryDirectory(dir=dist, prefix="build-") as tmp:
        output = Path(tmp)
        snapshot = output / "source"
        for name in files:
            target = snapshot / name
            target.parent.mkdir(exist_ok=True, parents=True)
            shutil.copyfile(root / name, target)
        wheel, version = build_wheel(snapshot, files, output)
        plugin = build_plugin(snapshot, files, output)
        source = output / f"qqmusic-agent-{version}-source.zip"
        archive(source, {f"qqmusic-agent-{version}/{name}": snapshot / name for name in files})
        subprocess.run([sys.executable, str(snapshot / "tools/check_wheel.py"), str(wheel)], check=True)
        artifacts = [wheel, plugin, source]
        sums = output / "SHA256SUMS"
        sums.write_text("".join(
            f"{hashlib.sha256(path.read_bytes()).hexdigest()}  {path.name}\n" for path in artifacts
        ), encoding="ascii", newline="\n")
        for path in [*artifacts, sums]:
            path.replace(dist / path.name)
            print(path.name)


if __name__ == "__main__":
    package()
