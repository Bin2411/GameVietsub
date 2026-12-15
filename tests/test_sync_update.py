import hashlib
import zipfile
from pathlib import Path

import pytest

from vietsub import updater
from vietsub.steam import current_user, sync_library, watch_paths


def _fake_steam(tmp_path: Path) -> Path:
    steam = tmp_path / "Steam"
    apps = steam / "steamapps"
    for d in ("Alpha", "Beta", "Gamma"):
        (apps / "common" / d).mkdir(parents=True)
    (apps / "libraryfolders.vdf").write_text(
        '"libraryfolders"\n{\n\t"0"\n\t{\n\t\t"path"\t\t"%s"\n\t}\n}\n' % str(steam).replace("\\", "\\\\"))
    for appid, name, flags in (("10", "Alpha", 4), ("20", "Beta", 4), ("30", "Gamma", 1026)):
        (apps / f"appmanifest_{appid}.acf").write_text(
            f'"AppState"\n{{\n\t"appid"\t\t"{appid}"\n\t"name"\t\t"{name}"\n\t"installdir"\t\t"{name}"\n'
            f'\t"StateFlags"\t\t"{flags}"\n}}\n')
    (steam / "config").mkdir()
    (steam / "config" / "loginusers.vdf").write_text(
        '"users"\n{\n\t"76561197960265738"\n\t{\n\t\t"AccountName"\t\t"other"\n\t\t"PersonaName"\t\t"Khac"\n'
        '\t\t"MostRecent"\t\t"0"\n\t}\n\t"76561197960265829"\n\t{\n\t\t"AccountName"\t\t"loki"\n'
        '\t\t"PersonaName"\t\t"Loki"\n\t\t"MostRecent"\t\t"1"\n\t}\n}\n')
    cfg = steam / "userdata" / "101" / "config"
    cfg.mkdir(parents=True)
    (cfg / "localconfig.vdf").write_text(
        '"UserLocalConfigStore"\n{\n\t"Software"\n\t{\n\t\t"valve"\n\t\t{\n\t\t\t"Steam"\n\t\t\t{\n'
        '\t\t\t\t"apps"\n\t\t\t\t{\n\t\t\t\t\t"20"\n\t\t\t\t\t{\n\t\t\t\t\t\t"LastPlayed"\t\t"1700000000"\n'
        '\t\t\t\t\t}\n\t\t\t\t\t"10"\n\t\t\t\t\t{\n\t\t\t\t\t\t"LastPlayed"\t\t"1600000000"\n'
        '\t\t\t\t\t}\n\t\t\t\t}\n\t\t\t}\n\t\t}\n\t}\n}\n')
    return steam


def test_sync_library_user_and_order(tmp_path):
    steam = _fake_steam(tmp_path)
    u = current_user(steam)
    assert u.persona == "Loki" and u.account_id == "101"
    games, user = sync_library(steam)
    assert user.account == "loki"
    assert [g.name for g in games] == ["Beta", "Alpha", "Gamma"]   # chơi gần nhất lên đầu
    assert [g.installed for g in games] == [True, True, False]      # Gamma đang cập nhật
    wp = watch_paths(steam)
    assert steam / "steamapps" in wp and steam / "steamapps" / "libraryfolders.vdf" in wp


def test_version_compare():
    assert updater.parse_version("v0.2.0") > updater.parse_version("0.1.9")
    assert updater.parse_version("1.0") == updater.parse_version("v1.0.0")[:2]


def test_rejects_foreign_hosts():
    with pytest.raises(ValueError):
        updater._get("https://evil.example.com/x.zip")
    with pytest.raises(ValueError):
        updater._get("http://github.com/x.zip")


def _make_release_zip(tmp_path: Path, version: str) -> Path:
    z = tmp_path / "GameVietsub-src.zip"
    with zipfile.ZipFile(z, "w") as f:
        f.writestr("game-vietsub/vietsub/__init__.py", f'__version__ = "{version}"\n')
        f.writestr("game-vietsub/run_app.py", "print('new')\n")
        f.writestr("game-vietsub/requirements.txt", "anthropic>=2.0\nnewlib\n")
    return z


def test_install_source_replaces_only_app_files(tmp_path, monkeypatch):
    app = tmp_path / "app"
    (app / "vietsub").mkdir(parents=True)
    (app / "vietsub" / "__init__.py").write_text('__version__ = "0.1.0"\n')
    (app / "vietsub" / "old.py").write_text("x")
    (app / "requirements.txt").write_text("anthropic>=2.0\n")
    (app / ".venv").mkdir()
    (app / ".venv" / "keep").write_text("venv")
    stage = tmp_path / "dl"; stage.mkdir()
    z = _make_release_zip(stage, "0.2.0")
    changed = updater.install_source(z, app)
    assert changed is True
    assert '0.2.0' in (app / "vietsub" / "__init__.py").read_text()
    assert not (app / "vietsub" / "old.py").exists()
    assert (app / ".venv" / "keep").read_text() == "venv"     # không động vào môi trường của người dùng


def test_zip_traversal_blocked(tmp_path):
    z = tmp_path / "bad.zip"
    with zipfile.ZipFile(z, "w") as f:
        f.writestr("../../evil.txt", "x")
    with pytest.raises(RuntimeError):
        updater._safe_extract(z, tmp_path / "out")


def test_download_checks_sha(tmp_path, monkeypatch):
    blob = b"zipdata"
    good = hashlib.sha256(blob).hexdigest()
    rel = updater.Release("0.2.0", "", "https://github.com/o/r/releases/download/v0.2.0/GameVietsub-src.zip",
                          "GameVietsub-src.zip", "https://github.com/o/r/releases/download/v0.2.0/SHA256SUMS.txt")
    pages = {rel.sums_url: f"{good}  GameVietsub-src.zip\n".encode(), rel.asset_url: blob}
    monkeypatch.setattr(updater, "_get", lambda url, timeout=30.0: pages[url])
    p = updater.download(rel)
    assert p.read_bytes() == blob
    pages[rel.asset_url] = b"tampered"
    with pytest.raises(RuntimeError):
        updater.download(rel)


def test_check_reads_latest_release(monkeypatch):
    import json
    payload = {"tag_name": "v9.9.9", "body": "Sửa lỗi", "assets": [
        {"name": "GameVietsub-src.zip", "browser_download_url": "https://github.com/o/r/releases/download/v9.9.9/GameVietsub-src.zip"},
        {"name": "SHA256SUMS.txt", "browser_download_url": "https://github.com/o/r/releases/download/v9.9.9/SHA256SUMS.txt"}]}
    monkeypatch.setattr(updater, "_get", lambda url, timeout=30.0: json.dumps(payload).encode())
    rel = updater.check("o/r")
    assert rel.version == "9.9.9" and rel.asset_name == "GameVietsub-src.zip"
    payload["tag_name"] = "v0.0.1"
    assert updater.check("o/r") is None
