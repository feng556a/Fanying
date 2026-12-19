"""Check the actual public snapshot, not whatever happens to be installed locally."""

import os
import posixpath
import re
from pathlib import Path
from urllib.parse import unquote
from zipfile import ZipFile

import pytest

from tools.package_companion import MANIFEST, ROOT, archive, build_plugin, public_files


def test_manifest_covers_runtime_tests_and_developer_tools():
    public = set(public_files(ROOT))
    assert {MANIFEST, "LICENSE", "pyproject.toml", ".github/workflows/ci.yml",
            "package-lock.json", "tools/check_wheel.py"} <= public
    for folder in ("src/qqm_agent", "adapters", "aurabot-module", "tests", "tools"):
        for path in (ROOT / folder).rglob("*"):
            if {".aurabot-cache", "node_modules", "__pycache__"} & set(path.relative_to(ROOT).parts):
                continue
            if path.suffix in {".py", ".css", ".js", ".cjs", ".mjs", ".cs", ".ps1", ".svg", ".html"}:
                assert path.relative_to(ROOT).as_posix() in public
    for name in public:
        assert not set(Path(name).parts) & {".cache", "auth", ".venv", "phase0", "probes", "node_modules"}
        assert not re.search(r"\.(dpapi|log|csv|sqlite\d*|db|pem|key|exe|dll|whl|zip)(-.*)?$", name, re.I)
        if name.endswith(".json"):
            assert name in {"package.json", "package-lock.json"}


def test_public_text_has_no_user_home_paths_or_private_key_material():
    # Match path shapes, never include real account names or keys in test data.
    patterns = (
        r"(?i)(?:[a-z]:[\\/]+Users[\\/]+|/home/|/Users/)[\w.-]+[\\/]",
        r"(?i)https://[^\s/:]+:[^\s/@]+@",
        r"-----BEGIN (?:RSA |OPENSSH |EC )?PRIVATE KEY-----",
        r"(?:gh[pousr]_|github_pat_)[A-Za-z0-9_]{30,}",
    )
    for name in public_files(ROOT):
        if name.endswith(".png"):
            continue
        data = (ROOT / name).read_text(encoding="utf-8")
        for pattern in patterns:
            if re.search(pattern, data):
                pytest.fail(f"Check the public contents of {name} before distributing")


def check_links(name, text, files):
    for link in re.findall(r"\]\(([^)\n]+)\)", text):
        target = unquote(link.strip("<>").partition("#")[0])
        if not target or target.startswith(("https://", "http://", "mailto:")):
            continue
        relative = posixpath.normpath(posixpath.join(posixpath.dirname(name), target))
        assert relative in files, f"{name} links to missing file: {target}"


def test_public_markdown_links_stay_in_snapshot():
    public = set(public_files(ROOT))
    for name in sorted(public):
        if name.endswith(".md"):
            check_links(name, (ROOT / name).read_text(encoding="utf-8"), public)


def test_standalone_plugin_has_runtime_license_and_valid_docs(tmp_path):
    with ZipFile(build_plugin(ROOT, public_files(ROOT), tmp_path)) as plugin:
        files = set(plugin.namelist())
        assert {"qq-music/index.mjs", "qq-music/panel.js", "qq-music/README.md",
                "qq-music/lib/qqm-runner.mjs"} <= files
        assert plugin.read("qq-music/LICENSE") == (ROOT / "LICENSE").read_bytes()
        assert not any(name.startswith("qq-music/test/") for name in files)
        for name in files:
            if name.endswith(".md"):
                check_links(name, plugin.read(name).decode("utf-8"), files)


@pytest.mark.parametrize("bad", ["../private", "/private", r"..\private", "x:/private",
                                  "x//y", "absent", "public.md\npublic.md"])
def test_reject_unknown_or_ambiguous_paths(tmp_path, bad):
    (tmp_path / "tools").mkdir()
    (tmp_path / "public.md").touch()
    (tmp_path / MANIFEST).write_text(bad, encoding="utf-8")
    with pytest.raises(ValueError):
        public_files(tmp_path)


def test_zip_uses_manifest_and_ignores_mtime(tmp_path):
    (tmp_path / "tools").mkdir()
    (tmp_path / MANIFEST).write_text("public.md\n", encoding="utf-8")
    doc = tmp_path / "public.md"
    doc.write_text("公开", encoding="utf-8")
    (tmp_path / "private.md").write_text("private", encoding="utf-8")
    entries = {name: tmp_path / name for name in public_files(tmp_path)}
    archive(tmp_path / "first.zip", entries)
    os.utime(doc, (1600000000, 1600000000))
    archive(tmp_path / "second.zip", entries)
    assert (tmp_path / "first.zip").read_bytes() == (tmp_path / "second.zip").read_bytes()
    with ZipFile(tmp_path / "first.zip") as z:
        assert z.namelist() == ["public.md"]
