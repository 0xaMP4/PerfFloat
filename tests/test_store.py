"""Tests of store: where files live, safe writes, and damaged files set aside.

Purpose: check `perffloat.store` in a temp folder (LOCALAPPDATA points there), never the
real AppData.
"""

import logging
from pathlib import Path

import pytest

from perffloat import store


@pytest.fixture
def home(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """Point LOCALAPPDATA to a temp folder; return the PerfFloat folder inside it."""
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    return tmp_path / "PerfFloat"


def test_paths(home: Path) -> None:
    """The app folder and the log file live under LOCALAPPDATA\\PerfFloat."""
    assert store.app_dir() == home
    assert store.log_path() == home / "perffloat.log"


def test_every_test_has_its_own_localappdata_iss093(tmp_path: Path) -> None:
    """ISS-093: a test that sets nothing still finds its files in its own temp folder, never
    in the owner's (where `main` would save over settings.json and meet the owner's copy)."""
    assert store.app_dir() == tmp_path / "PerfFloat"


def test_missing_file_gives_none_silently(home: Path, caplog: pytest.LogCaptureFixture) -> None:
    """R17: no file yet (first run) gives None, nothing logged."""
    with caplog.at_level(logging.INFO, logger="perffloat.store"):
        assert store.load_json("settings.json") is None
    assert caplog.messages == []


def test_save_then_load_r10(home: Path) -> None:
    """R10: saved data comes back the same; the missing folder is made; no .tmp left."""
    data = {"interval_ms": 250, "metrics": [{"id": "cpu", "visible": False}], "x": None}
    store.save_json("settings.json", data)
    assert store.load_json("settings.json") == data
    assert sorted(p.name for p in home.iterdir()) == ["settings.json"]


@pytest.mark.parametrize("content", [b"{not json", b"[1, 2]", b"\xff\xfe\x00", b""])
def test_damaged_file_set_aside_r17(
    home: Path, content: bytes, caplog: pytest.LogCaptureFixture
) -> None:
    """R17: bad JSON, JSON that is not an object, bad text: kept as .bad, logged, None."""
    home.mkdir()
    (home / "settings.json").write_bytes(content)
    with caplog.at_level(logging.WARNING, logger="perffloat.store"):
        assert store.load_json("settings.json") is None
    assert (home / "settings.json.bad").read_bytes() == content
    assert not (home / "settings.json").exists()
    assert caplog.messages == ["store: settings.json damaged, kept as settings.json.bad"]


def test_file_with_bom_is_loaded(home: Path, caplog: pytest.LogCaptureFixture) -> None:
    """A file saved with a BOM (Notepad, PowerShell 5.1) loads and is not set aside."""
    home.mkdir()
    (home / "settings.json").write_bytes(b'\xef\xbb\xbf{"interval_ms": 500}')
    with caplog.at_level(logging.WARNING, logger="perffloat.store"):
        assert store.load_json("settings.json") == {"interval_ms": 500}
    assert caplog.messages == []
    assert not (home / "settings.json.bad").exists()


def test_absurdly_deep_nesting_set_aside_r17(home: Path, caplog: pytest.LogCaptureFixture) -> None:
    """R17: 100 000 nested lists overflow the JSON reader; the file is kept as .bad, None."""
    home.mkdir()
    (home / "settings.json").write_text("[" * 100000, encoding="utf-8")
    with caplog.at_level(logging.WARNING, logger="perffloat.store"):
        assert store.load_json("settings.json") is None
    assert (home / "settings.json.bad").exists()
    assert caplog.messages == ["store: settings.json damaged, kept as settings.json.bad"]


def test_older_bad_copy_replaced(home: Path) -> None:
    """A second damaged file replaces the older .bad copy."""
    home.mkdir()
    (home / "settings.json.bad").write_text("old", encoding="utf-8")
    (home / "settings.json").write_text("new{", encoding="utf-8")
    assert store.load_json("settings.json") is None
    assert (home / "settings.json.bad").read_text(encoding="utf-8") == "new{"


def test_unreadable_file_logged_and_left(home: Path, caplog: pytest.LogCaptureFixture) -> None:
    """A file that cannot be opened (here a folder of that name) is logged, left alone, None."""
    (home / "settings.json").mkdir(parents=True)
    with caplog.at_level(logging.WARNING, logger="perffloat.store"):
        assert store.load_json("settings.json") is None
    assert (home / "settings.json").is_dir()
    assert len(caplog.messages) == 1
    assert caplog.messages[0].startswith("store: settings.json not read: ")


def test_folder_not_writable_logged_program_goes_on(
    home: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """AppData not writable (a file where the folder should be): logged, no exception."""
    home.write_text("a file, not a folder", encoding="utf-8")
    with caplog.at_level(logging.WARNING, logger="perffloat.store"):
        store.save_json("settings.json", {"interval_ms": 1000})
    assert len(caplog.messages) == 1
    assert caplog.messages[0].startswith("store: settings.json not saved: ")
    assert home.read_text(encoding="utf-8") == "a file, not a folder"


def test_failed_save_keeps_old_file(
    home: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """A save that fails on the final rename leaves the previous file whole."""
    store.save_json("settings.json", {"interval_ms": 500})

    def locked(*_: object) -> None:
        """Fail like Windows does when another program holds the file."""
        raise PermissionError("file in use")

    with monkeypatch.context() as patch, caplog.at_level(logging.WARNING, logger="perffloat.store"):
        patch.setattr(store.os, "replace", locked)
        store.save_json("settings.json", {"interval_ms": 2000})
    assert store.load_json("settings.json") == {"interval_ms": 500}
    assert len(caplog.messages) == 1
    assert caplog.messages[0].startswith("store: settings.json not saved: ")


def test_damaged_file_that_cannot_be_renamed(
    home: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """A damaged file that cannot be renamed (held by another program): logged, None."""
    home.mkdir()
    (home / "settings.json").write_text("{", encoding="utf-8")

    def locked(*_: object) -> None:
        """Fail like Windows does when another program holds the file."""
        raise PermissionError("file in use")

    monkeypatch.setattr(Path, "replace", locked)
    with caplog.at_level(logging.WARNING, logger="perffloat.store"):
        assert store.load_json("settings.json") is None
    assert caplog.messages == [
        "store: settings.json damaged, could not keep it as settings.json.bad: file in use"
    ]


REFUSED = "store: settings.json not saved: it could not be read at start, it is left as it is"


def test_unreadable_file_never_saved_over_iss034_r17(
    home: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """ISS-034, R17: a settings.json there but not readable is flagged and never saved over."""
    home.mkdir()
    (home / "settings.json").write_text('{"interval_ms": 500}', encoding="utf-8")

    def locked(*_: object, **__: object) -> str:
        """Fail like Windows does when another program holds the file."""
        raise PermissionError("file in use")

    file = store.JsonFile("settings.json")
    with monkeypatch.context() as patch:
        patch.setattr(Path, "read_text", locked)
        assert file.load() is None
    assert file.kept_away
    with caplog.at_level(logging.WARNING, logger="perffloat.store"):
        assert not file.save({"interval_ms": 1000})
        assert not file.save({"interval_ms": 2000})
    assert (home / "settings.json").read_text(encoding="utf-8") == '{"interval_ms": 500}'
    # Each refused save is logged (settings saves follow the user's own changes).
    assert caplog.messages == ["store: settings.json not read: file in use", REFUSED, REFUSED]


def test_damaged_file_not_set_aside_never_saved_over_iss034(
    home: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """ISS-034: a damaged file that could not be renamed .bad is not saved over either."""
    home.mkdir()
    (home / "settings.json").write_text("{", encoding="utf-8")

    def locked(*_: object) -> None:
        """Fail like Windows does when another program holds the file."""
        raise PermissionError("file in use")

    file = store.JsonFile("settings.json")
    with monkeypatch.context() as patch:
        patch.setattr(Path, "replace", locked)
        assert file.load() is None
    with caplog.at_level(logging.WARNING, logger="perffloat.store"):
        file.save({"interval_ms": 1000})
    assert (home / "settings.json").read_text(encoding="utf-8") == "{"
    assert caplog.messages == [
        "store: settings.json damaged, could not keep it as settings.json.bad: file in use",
        REFUSED,
    ]


def test_missing_or_set_aside_file_is_saved_iss034(home: Path) -> None:
    """ISS-034: no file yet, or a damaged one kept as .bad: the save goes ahead."""
    settings_file, history_file = store.JsonFile("settings.json"), store.JsonFile("history.json")
    assert settings_file.load() is None
    assert settings_file.save({"interval_ms": 1000})
    assert store.load_json("settings.json") == {"interval_ms": 1000}
    (home / "history.json").write_text("{", encoding="utf-8")
    assert history_file.load() is None
    assert history_file.save({"series": {}})
    assert store.load_json("history.json") == {"series": {}}
    assert not (settings_file.kept_away or history_file.kept_away)


def test_refusal_logged_once_with_tell_once_iss055(
    home: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """ISS-055: a file held at start (here a folder) and saved every 60 s with `tell_once`:
    every save is refused, the "not saved" line is logged once for the run."""
    (home / "history.json").mkdir(parents=True)
    file = store.JsonFile("history.json", tell_once=True)
    with caplog.at_level(logging.WARNING, logger="perffloat.store"):
        assert file.load() is None
        assert [file.save({"series": {}}) for _ in range(3)] == [False, False, False]
    assert (home / "history.json").is_dir()
    refused = "store: history.json not saved: it could not be read at start, it is left as it is"
    assert caplog.messages[1:] == [refused]


def test_set_aside_keeps_bad_copy_then_saves_new_file_r17(
    home: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """R17, ISS-033: valid JSON its reader rejected is kept as .bad (logged); the next save
    writes a new file."""
    home.mkdir()
    (home / "history.json").write_text('{"series": 5}', encoding="utf-8")
    file = store.JsonFile("history.json")
    assert file.load() == {"series": 5}
    with caplog.at_level(logging.WARNING, logger="perffloat.store"):
        file.set_aside()
    assert (home / "history.json.bad").read_text(encoding="utf-8") == '{"series": 5}'
    assert caplog.messages == ["store: history.json damaged, kept as history.json.bad"]
    assert file.save({"series": {}})
    assert store.load_json("history.json") == {"series": {}}
    assert (home / "history.json.bad").read_text(encoding="utf-8") == '{"series": 5}'


def test_set_aside_refused_never_saved_over_iss034(
    home: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """ISS-034: a rejected file that cannot be renamed .bad (held) is logged, not saved over."""
    home.mkdir()
    (home / "history.json").write_text('{"series": 5}', encoding="utf-8")
    file = store.JsonFile("history.json")
    file.load()

    def locked(*_: object) -> None:
        """Fail like Windows does when another program holds the file."""
        raise PermissionError("file in use")

    with monkeypatch.context() as patch, caplog.at_level(logging.WARNING, logger="perffloat.store"):
        patch.setattr(Path, "replace", locked)
        file.set_aside()
    assert not file.save({"series": {}})
    assert (home / "history.json").read_text(encoding="utf-8") == '{"series": 5}'
    assert caplog.messages == [
        "store: history.json damaged, could not keep it as history.json.bad: file in use",
        "store: history.json not saved: it could not be read at start, it is left as it is",
    ]
