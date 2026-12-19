"""Every test starts with empty account, listening history and catalog paths."""

import pytest

from qqm_agent import bgm


@pytest.fixture(autouse=True)
def isolated_user_paths(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setenv("QQM_CACHE_DIR", str(tmp_path / "anonymous"))
    monkeypatch.delenv("QQM_SMTC_SOURCE_ID", raising=False)
    monkeypatch.delenv("QQM_PLAYER_EXE", raising=False)
    monkeypatch.setattr(bgm, "DEFAULT_MANIFEST", tmp_path / "unused-manifest.json")
