"""Every text the program shows, in French and English (R23, ADR 0004 and 0005).

Purpose: one place for all shown texts; `t(key)` returns the one in the language of `language()`.
Screen cards add their keys to both tables; a test checks the two tables have the same keys.
"""

import ctypes
import functools
import logging
import os
from ctypes import wintypes

log = logging.getLogger(__name__)

TEXTS: dict[str, dict[str, str]] = {
    "en": {
        "error_title": "PerfFloat",
        "error_stopped": "PerfFloat stopped on an error.",
        "error_details": "Details: {path}",
        "error_no_log": "No log file could be written.\nError: {error}",
        "n/a": "n/a",
        "title": "PerfFloat",
        "avg": "avg {value}",
        "no_metric": "No metric shown",
        "settings_title": "PerfFloat - Settings",
        "graph": "Graph",
        "window": "Window",
        "interval": "Update interval (ms)",
        "x_range": "Time shown (s)",
        "y_min": "Graph bottom (%)",
        "y_max": "Graph top (%)",
        "mean_window": "Average over (s)",
        "opacity": "Opacity (%)",
        "size": "Size (%)",
        "language": "Language",
        "language_auto": "Automatic (Windows)",
        "language_fr": "Français",
        "language_en": "English",
        "fast_warning": "Faster than 1 s uses more CPU.",
        "metrics": "Metrics",
        "warn_col": "Warn. %",
        "crit_col": "Crit. %",
        "colour_title": "Colour of {name}",
        "default_name": "Default name",
        "start_with_windows": "Start with Windows",
        "autostart_failed": "Windows refused the change.",
        "autostart_broken": "Windows cannot start PerfFloat from this entry.",
    },
    "fr": {
        "error_title": "PerfFloat",
        "error_stopped": "PerfFloat s'est arrêté sur une erreur.",
        "error_details": "Détails : {path}",
        "error_no_log": "Aucun fichier journal n'a pu être écrit.\nErreur : {error}",
        "n/a": "n/d",
        "title": "PerfFloat",
        "avg": "moy. {value}",
        "no_metric": "Aucune mesure affichée",
        "settings_title": "PerfFloat - Paramètres",
        "graph": "Graphique",
        "window": "Fenêtre",
        "interval": "Intervalle de mise à jour (ms)",
        "x_range": "Durée affichée (s)",
        "y_min": "Bas du graphique (%)",
        "y_max": "Haut du graphique (%)",
        "mean_window": "Moyenne sur (s)",
        "opacity": "Opacité (%)",
        "size": "Taille (%)",
        "language": "Langue",
        "language_auto": "Automatique (Windows)",
        "language_fr": "Français",
        "language_en": "English",
        "fast_warning": "Plus rapide que 1 s : utilise plus de processeur.",
        "metrics": "Mesures",
        "warn_col": "Alerte %",
        "crit_col": "Critique %",
        "colour_title": "Couleur de {name}",
        "default_name": "Nom par défaut",
        "start_with_windows": "Démarrer avec Windows",
        "autostart_failed": "Windows a refusé le changement.",
        "autostart_broken": "Windows ne peut pas lancer PerfFloat depuis cette entrée.",
    },
}

_reported: set[str] = set()


_get_ui_language = ctypes.WinDLL("kernel32").GetUserDefaultUILanguage
_get_ui_language.argtypes = []
_get_ui_language.restype = wintypes.WORD

FRENCH = 0x0C  # primary language of every French id (0x040C France, 0x0C0C Canada...)


def _ui_language_id() -> int:
    """Return the Windows display language id (LANGID)."""
    return int(_get_ui_language())


_choice = ["auto"]  # the owner's `Settings.language`, given by `choose`


def choose(choice: str) -> None:
    """Take the owner's choice, "auto", "fr" or "en"; "auto" reads Windows again."""
    _choice[0] = choice
    language.cache_clear()


@functools.cache
def language() -> str:
    """Return "fr" or "en", kept until the next `choose`: PERFFLOAT_LANG if set, else the
    owner's choice, else French for a French Windows."""
    forced = os.environ.get("PERFFLOAT_LANG", "").strip().lower()
    if forced in TEXTS:
        return forced
    if forced:
        log.warning("texts: PERFFLOAT_LANG=%r ignored (use fr or en)", forced)
    if _choice[0] in TEXTS:
        return _choice[0]
    try:
        return "fr" if _ui_language_id() & 0x3FF == FRENCH else "en"
    except OSError as err:
        log.warning("texts: Windows language unknown, using English: %s", err)
        return "en"


def t(key: str, **fields: str) -> str:
    """Return the text of `key` with its `{slots}` filled; an unknown key gives the key itself."""
    text = TEXTS[language()].get(key)
    if text is None:
        if key not in _reported:
            _reported.add(key)
            log.warning("texts: unknown key %r", key)
        return key
    try:
        return text.format(**fields)
    except KeyError as err:
        log.warning("texts: key %r is missing the value %s", key, err)
        return text
