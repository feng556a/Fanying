"""Build and smoke-test an offline Windows distribution from the checked wheel and source.

Use a dedicated CPython 3.12 x64 environment with the build extra. This script
never copies a working tree's site-packages wholesale or includes user profiles.
"""

import base64
import hashlib
import importlib.metadata as metadata
import json
import os
import shutil
import subprocess
import sys
from email.parser import BytesParser
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

from package_companion import DIST, ROOT, archive, package

CSC = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"


def copy_runtime(dest: Path, wheel: Path):
    base = Path(sys.base_prefix)
    dest.mkdir(parents=True)
    for name in ("python.exe", "python3.dll", "python312.dll", "vcruntime140.dll", "vcruntime140_1.dll", "LICENSE.txt"):
        shutil.copyfile(base / name, dest / name)
    (dest / "python312._pth").write_text(".\nDLLs\nLib\nLib/site-packages\nimport site\n", encoding="ascii")
    dlls = dest / "DLLs"
    dlls.mkdir()
    for lib in (base / "DLLs").iterdir():
        if (lib.suffix.lower() in {".dll", ".pyd"} and not lib.stem.startswith(("_test", "_tk", "tk", "tcl"))
                and not lib.is_symlink()):
            shutil.copyfile(lib, dlls / lib.name)
    for lib in (base / "Lib").rglob("*.py"):
        rel = lib.relative_to(base / "Lib")
        if (rel.parts[0].removesuffix(".py") not in sys.stdlib_module_names or
                {"__pycache__", "test", "tests", "tkinter", "idlelib", "venv", "ensurepip"} & set(rel.parts)):
            continue
        if lib.resolve() != lib:
            raise ValueError("Redirected standard library module")
        (dest / "Lib" / rel.parent).mkdir(parents=True, exist_ok=True)
        shutil.copyfile(lib, dest / "Lib" / rel)
    site = dest / "Lib" / "site-packages"
    with ZipFile(wheel) as z:
        meta, = (name for name in z.namelist() if name.endswith(".dist-info/METADATA"))
        info = BytesParser().parsebytes(z.read(meta))
        z.extractall(site)
    queue = list(info.get_all("Requires-Dist", []))
    recorded = {}
    for spec in queue:
        req = Requirement(spec)
        if req.marker and not req.marker.evaluate():
            continue
        key = canonicalize_name(req.name)
        dist = metadata.distribution(key)
        if not req.specifier.contains(dist.version, prereleases=True):
            raise ValueError(f"Installed version does not satisfy {req}")
        if key in recorded:
            continue
        recorded[key] = dist.version
        queue.extend(dist.requires or [])
        for rel in dist.files or []:
            if (".." in rel.parts or rel.is_absolute() or "\\" in str(rel) or ":" in str(rel)
                    or rel.name in {"RECORD", "INSTALLER", "direct_url.json", "REQUESTED"}
                    or "__pycache__" in rel.parts or rel.suffix in {".pyc", ".pth"}):
                continue
            src = Path(dist.locate_file(rel))
            if not src.is_file() or src.resolve() != src or not rel.hash or rel.hash.mode != "sha256":
                raise ValueError(f"Unverified dependency file {key}/{rel}")
            content = src.read_bytes()
            digest = base64.urlsafe_b64encode(hashlib.sha256(content).digest()).decode("ascii").rstrip("=")
            if digest != rel.hash.value:
                raise ValueError(f"Modified dependency file {key}/{rel}")
            target = site / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
    return recorded


def smoke(install: Path):
    with TemporaryDirectory(prefix="offline-", dir=install.parent) as tmp:
        env = {**os.environ, "LOCALAPPDATA": tmp, "TEMP": tmp, "TMP": tmp,
               "QQM_CACHE_DIR": str(Path(tmp) / "cache"), "PYTHONPATH": "", "QQM_ENGINE": "qqmusic"}
        cli = install / "app" / "qqm.exe"
        python = install / "app" / "runtime" / "python.exe"

        def run(*cmd):
            p = subprocess.run(cmd, cwd=tmp, env=env, capture_output=True, timeout=90,
                               creationflags=subprocess.CREATE_NO_WINDOW)
            if p.returncode:
                print(p.stderr.decode("utf-8", "replace")[-1200:])
                raise RuntimeError(f"Desktop smoke failed for {Path(cmd[0]).name}")
            return p

        run(python, "-I", "-B", "-c", "import qqmusic_api, comtypes, PIL, winrt.windows.media.control, "
            "qqm_agent.companion.desktop_host, qqm_agent.engines, cryptography, niquests")
        for args in (("--version",), ("companion", "shelf"), ("engine", "list"),
                     ("player", "play", "0039MnYb0qxYhV"), ("mcp", "--dry-run")):
            p = run(cli, *args)
            if len(p.stdout.splitlines()) != 1 or not json.loads(p.stdout)["ok"]:
                raise ValueError(f"Unexpected CLI output for {args[0]}")
        if b"PASS desktop" not in run(install / "Fanying.exe", "--verify").stderr:
            raise ValueError("Missing WebView2 verification result")
        print("PASS clean Windows runtime, installed CLI, WebView2, mini, tray and offline engine switch")


def build():
    if sys.platform != "win32" or sys.version_info[:2] != (3, 12) or sys.maxsize <= 2**32:
        raise SystemExit("The desktop package requires Windows and CPython 3.12 x64.")
    package()
    sums = (DIST / "SHA256SUMS").read_text("ascii")
    wheel, = (DIST / line.split("  ")[1] for line in sums.splitlines() if line.endswith(".whl"))
    version = wheel.name.split("-")[1]
    subprocess.run(["powershell.exe", "-NoProfile", "-File", str(ROOT / "adapters/desktop/build.ps1")],
                   cwd=ROOT, check=True)
    bin_dir = ROOT / ".cache/desktop/bin"
    with TemporaryDirectory(dir=DIST, prefix="desktop-") as temp:
        tmp = Path(temp)
        stage = tmp / "portable"
        app = stage / "app"
        app.mkdir(parents=True)
        for name in ["Fanying.exe", "app/qqm.exe", "app/Fanying.ico", "app/LICENSE.txt", "app/NOTICE.txt",
                     "app/WebView2Loader.dll", "app/Microsoft.Web.WebView2.Core.dll",
                     "app/Microsoft.Web.WebView2.WinForms.dll", "app/dock/Fanying.Go.exe",
                     "app/dock/Microsoft.Web.WebView2.WinForms.dll", "app/dock/Microsoft.Web.WebView2.Core.dll",
                     "app/dock/WebView2Loader.dll", "app/dock/web/index.html", "app/dock/web/bridge.js",
                     "app/dock/web/xiya-dock.js", "app/dock/web/xiya-dock.css", "app/dock/web/tide.svg"]:
            (stage / name).parent.mkdir(exist_ok=True, parents=True)
            shutil.copyfile(bin_dir / name, stage / name)
        deps = copy_runtime(app / "runtime", wheel)
        shutil.copyfile(ROOT / "LICENSE", app / "COPYING")
        shutil.copyfile(ROOT / "docs/desktop.md", app / "README.md")
        (app / "DEPENDENCIES.txt").write_text(
            f"CPython {sys.version.split()[0]} (runtime/LICENSE.txt)\nWebView2 SDK (LICENSE.txt and NOTICE.txt)\n"
            "Python dependency notices are included in runtime/Lib/site-packages/*.dist-info\n\n"
            + "CPython source: https://www.python.org/downloads/source/\n"
            + "Dependency versions and upstream source distributions (where available):\n"
            + "".join(f"{name}=={v}  https://pypi.org/project/{name}/{v}/#files\n"
                      for name, v in sorted(deps.items())), encoding="utf-8")
        portable = tmp / f"Fanying-{version}-windows-x64.zip"
        archive(portable, {f.relative_to(stage).as_posix(): f for f in stage.rglob("*") if f.is_file()})
        installer = tmp / f"Fanying-{version}-Setup.exe"
        stamp = tmp / "Version.cs"
        stamp.write_text(f'[assembly: System.Reflection.AssemblyVersion("{version}.0")]\n', encoding="ascii")
        subprocess.run([str(CSC), "/nologo", "/codepage:65001", "/platform:x64", "/target:winexe",
                        "/optimize+", f"/out:{installer}", f"/win32icon:{app / 'Fanying.ico'}",
                        f"/resource:{portable},portable.zip", "/r:System.Windows.Forms.dll",
                        "/r:System.IO.Compression.dll", "/r:System.IO.Compression.FileSystem.dll",
                        "/r:Microsoft.CSharp.dll", str(ROOT / "adapters/desktop/Setup.cs"), str(stamp)], check=True)
        install = tmp / "安装 验收"
        subprocess.run([str(installer), "--extract", str(install)], check=True, timeout=120)
        for file in stage.rglob("*"):
            if file.is_file() and file.read_bytes() != (install / file.relative_to(stage)).read_bytes():
                raise ValueError("Installed files differ from portable build")
        smoke(install)
        for file in (portable, installer):
            sums += f"{hashlib.sha256(file.read_bytes()).hexdigest()}  {file.name}\n"
            file.replace(DIST / file.name)
            print(file.name)
        (tmp / "SHA256SUMS").write_text(sums, encoding="ascii", newline="\n")
        (tmp / "SHA256SUMS").replace(DIST / "SHA256SUMS")


if __name__ == "__main__":
    build()
