"""Tests for perffloat.texts.

Purpose: prove the French and English tables match, `t()` falls back to the key without
crashing, and the language is chosen from PERFFLOAT_LANG or the Windows language (R23).
"""

import logging
import string

import pytest

from perffloat import texts


def slots(text: str) -> set[str]:
    """Return the `{name}` slots of a text."""
    return {name for _, name, _, _ in string.Formatter().parse(text) if name}


def test_tables_have_the_same_keys_and_slots_r23() -> None:
    """R23: every key exists in French and English, with the same `{slots}`."""
    assert texts.TEXTS["fr"].keys() == texts.TEXTS["en"].keys()
    for key, english in texts.TEXTS["en"].items():
        assert slots(texts.TEXTS["fr"][key]) == slots(english), key


def test_t_follows_the_language_r23(monkeypatch: pytest.MonkeyPatch) -> None:
    """R23: the same key gives the English or the French text, slots filled."""
    monkeypatch.setenv("PERFFLOAT_LANG", "en")
    assert texts.t("error_details", path="C:/x.log") == "Details: C:/x.log"
    texts.language.cache_clear()
    monkeypatch.setenv("PERFFLOAT_LANG", "fr")
    assert texts.t("error_details", path="C:/x.log") == "Détails : C:/x.log"


def test_unknown_key_gives_the_key_and_logs_once(caplog: pytest.LogCaptureFixture) -> None:
    """An unknown key is shown as itself; it is logged the first time only."""
    with caplog.at_level(logging.WARNING, logger="perffloat.texts"):
        assert texts.t("no_such_key") == "no_such_key"
        assert texts.t("no_such_key") == "no_such_key"
    assert caplog.messages == ["texts: unknown key 'no_such_key'"]


def test_missing_slot_value_gives_the_raw_text(caplog: pytest.LogCaptureFixture) -> None:
    """A slot with no value must not crash the error box: raw text, logged."""
    with caplog.at_level(logging.WARNING, logger="perffloat.texts"):
        assert texts.t("error_details") == "Details: {path}"
    assert caplog.messages == ["texts: key 'error_details' is missing the value 'path'"]


@pytest.mark.parametrize(
    ("language_id", "expected"),
    [(0x040C, "fr"), (0x0C0C, "fr"), (0x0409, "en"), (0x0407, "en")],
)
def test_language_from_windows_id_r23(
    monkeypatch: pytest.MonkeyPatch, language_id: int, expected: str
) -> None:
    """R23: French (France, Canada) gives fr; English and German give en."""
    monkeypatch.delenv("PERFFLOAT_LANG")
    monkeypatch.setattr(texts, "_ui_language_id", lambda: language_id)
    assert texts.language() == expected


def test_language_when_windows_call_fails_is_english_and_logged(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """The Windows call fails: English, and the reason is logged."""

    def broken() -> int:
        """Fail like a Windows call can."""
        raise OSError("no kernel32")

    monkeypatch.delenv("PERFFLOAT_LANG")
    monkeypatch.setattr(texts, "_ui_language_id", broken)
    with caplog.at_level(logging.WARNING, logger="perffloat.texts"):
        assert texts.language() == "en"
    assert caplog.messages == ["texts: Windows language unknown, using English: no kernel32"]


def test_env_forces_the_language_even_in_capitals(monkeypatch: pytest.MonkeyPatch) -> None:
    """PERFFLOAT_LANG=FR wins over a German Windows."""
    monkeypatch.setenv("PERFFLOAT_LANG", " FR ")
    monkeypatch.setattr(texts, "_ui_language_id", lambda: 0x0407)
    assert texts.language() == "fr"


def test_bad_env_value_is_ignored_and_logged(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """PERFFLOAT_LANG=de is not offered: logged, the Windows language is used."""
    monkeypatch.setenv("PERFFLOAT_LANG", "de")
    monkeypatch.setattr(texts, "_ui_language_id", lambda: 0x040C)
    with caplog.at_level(logging.WARNING, logger="perffloat.texts"):
        assert texts.language() == "fr"
    assert caplog.messages == ["texts: PERFFLOAT_LANG='de' ignored (use fr or en)"]


def test_live_windows_language_call_gives_a_known_language(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The real Windows call returns a language id, and it maps to fr or en."""
    monkeypatch.delenv("PERFFLOAT_LANG")
    assert 0 < texts._ui_language_id() <= 0xFFFF
    assert texts.language() in ("fr", "en")
