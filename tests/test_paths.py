import sys

from rimlink.core import paths


def test_folders_follow_the_xdg_variables(tmp_path, monkeypatch):
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    assert paths.config_dir() == tmp_path / ".config" / "rimlink"
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "other"))
    assert paths.config_dir() == tmp_path / "other" / "rimlink"


def test_the_commit_is_only_known_when_installed(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    venv = tmp_path / "rimlink" / "venv"
    venv.mkdir(parents=True)
    (tmp_path / "rimlink" / "commit").write_text("abc\n")
    assert paths.installed_commit() == ""
    monkeypatch.setattr(sys, "prefix", str(venv))
    assert paths.installed_commit() == "abc"
