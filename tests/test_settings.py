"""Tests of settings: defaults, limits, wrong types and the merge of found metrics.

Purpose: check `perffloat.settings` with fake detection results (plain `MetricInfo`s).
"""

import logging
from pathlib import Path

import pytest

from perffloat import settings, store
from perffloat.metrics import detect

PC_GPUS = [("0x0_0x1", "NVIDIA"), ("0x0_0x2", "Intel")]
PC = detect(["C:", "D:"], PC_GPUS)


def ids(s: settings.Settings) -> list[str]:
    """Metric ids in display order."""
    return [m.id for m in s.metrics]


def test_defaults_values_r3_r11() -> None:
    """R3 R11: default numbers; CPU, GPUs, C: and RAM shown, D: hidden; DESIGN colours."""
    s = settings.defaults(PC)
    assert (s.interval_ms, s.x_range_s, s.y_min, s.y_max) == (1000, 60, 0.0, 100.0)
    assert (s.mean_window_s, s.opacity, s.mode) == (300, 0.9, "full")
    assert (s.on_top, s.start_with_windows, s.docked) == (True, False, False)
    assert ids(s) == ["cpu", "gpu0", "gpu1", "disk_C", "disk_D", "ram"]
    assert [m.visible for m in s.metrics] == [True, True, True, True, False, True]
    assert [m.colour for m in s.metrics] == [
        "#3794FF",
        "#2EC4B6",
        "#7BC96F",
        "#E879C7",  # drives pink: owner decision 2026-11-24 (S12b)
        "#D16BB5",
        "#B180D7",
    ]
    assert all((m.warn, m.crit) == (80.0, 95.0) for m in s.metrics)


def test_drive_defaults_pink_in_turn_r12() -> None:
    """R12: drive colours are pink, never the warning orange or red, and go round in turn."""
    s = settings.defaults(detect(["C:", "D:", "E:", "F:"], []))
    drives = [m.colour for m in s.metrics if m.id.startswith("disk_")]
    assert drives == ["#E879C7", "#D16BB5", "#F0A3DC", "#E879C7"]


THREE_DRIVES = detect(["C:", "D:", "E:"], [])
MOVED = "settings: drive colours moved to the new defaults"


def test_old_drive_defaults_move_to_pink_logged_once_r12(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """R12: drives on an old default colour (any case) get the pink one of the same place, one
    log line for all."""
    d = {
        "metrics": [
            {"id": "disk_C", "colour": "#E5A50A"},
            {"id": "disk_D", "colour": "#d9822b"},
            {"id": "disk_E", "colour": "#C9A227"},
        ]
    }
    with caplog.at_level(logging.INFO, logger="perffloat.settings"):
        s = settings.from_dict(d, THREE_DRIVES)
    assert [m.colour for m in s.metrics[:3]] == ["#E879C7", "#D16BB5", "#F0A3DC"]
    assert caplog.messages == [MOVED]


def test_drive_colour_picked_after_the_move_kept_iss077(caplog: pytest.LogCaptureFixture) -> None:
    """ISS-077, owner B: a file whose drive colours were already moved keeps a drive set by
    hand to an old default colour, nothing logged."""
    d = {"drive_colours_moved": True, "metrics": [{"id": "disk_C", "colour": "#E5A50A"}]}
    with caplog.at_level(logging.INFO, logger="perffloat.settings"):
        s = settings.from_dict(d, THREE_DRIVES)
    assert s.metrics[0].colour == "#E5A50A"
    assert caplog.messages == []


def test_loaded_settings_saved_as_moved_iss077() -> None:
    """ISS-077: after a load the move is done, so the next save marks it; plain defaults
    (never loaded) are not marked."""
    d = {"metrics": [{"id": "disk_C", "colour": "#E5A50A"}]}
    assert settings.to_dict(settings.from_dict(d, THREE_DRIVES))["drive_colours_moved"] is True
    assert settings.to_dict(settings.from_dict({}, THREE_DRIVES))["drive_colours_moved"] is True
    assert settings.to_dict(settings.defaults(THREE_DRIVES))["drive_colours_moved"] is False


def test_hand_picked_drive_colour_kept_r10(caplog: pytest.LogCaptureFixture) -> None:
    """R10: a drive colour that is not an old default is kept, nothing logged."""
    d = {"metrics": [{"id": "disk_D", "colour": "#123456"}]}
    with caplog.at_level(logging.INFO, logger="perffloat.settings"):
        s = settings.from_dict(d, THREE_DRIVES)
    assert s.metrics[0].colour == "#123456"
    assert caplog.messages == []


def test_old_default_on_cpu_kept_r10(caplog: pytest.LogCaptureFixture) -> None:
    """R10: an old drive colour picked by hand for the CPU is kept, nothing logged."""
    d = {"metrics": [{"id": "cpu", "colour": "#E5A50A"}]}
    with caplog.at_level(logging.INFO, logger="perffloat.settings"):
        s = settings.from_dict(d, THREE_DRIVES)
    assert s.metrics[0].colour == "#E5A50A"
    assert caplog.messages == []


def test_next_save_writes_pink_same_format_r14(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """R14: a settings file with the old drive colours, loaded then saved, holds the pink ones
    and the same keys."""
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    old = settings.to_dict(settings.defaults(PC))
    old["metrics"][3]["colour"], old["metrics"][4]["colour"] = "#E5A50A", "#D9822B"
    store.save_json("settings.json", old)
    s = settings.from_dict(store.load_json("settings.json") or {}, PC)
    store.save_json("settings.json", settings.to_dict(s))
    new = store.load_json("settings.json")
    assert isinstance(new, dict)
    assert [m["colour"] for m in new["metrics"][3:5]] == ["#E879C7", "#D16BB5"]
    assert new.keys() == old.keys()
    assert [m.keys() for m in new["metrics"]] == [m.keys() for m in old["metrics"]]


def test_interval_clamped_to_bounds_r11() -> None:
    """R11: 50 ms becomes 100 ms, 20 s becomes 10 s."""
    assert settings.from_dict({"interval_ms": 50}, PC).interval_ms == 100
    assert settings.from_dict({"interval_ms": 20000}, PC).interval_ms == 10000
    assert settings.from_dict({"interval_ms": 250}, PC).interval_ms == 250


def test_is_fast_below_one_second_r11() -> None:
    """R11: the CPU warning flag is on below 1000 ms only."""
    assert settings.is_fast(settings.from_dict({"interval_ms": 999}, PC))
    assert not settings.is_fast(settings.from_dict({"interval_ms": 1000}, PC))


def test_set_value_takes_a_number_r10() -> None:
    """R10: the settings window's way in: a number inside its limits is taken as is."""
    s = settings.defaults(PC)
    assert settings.set_value(s, "interval_ms", 250.0)
    assert settings.set_value(s, "opacity", 0.5)
    assert (s.interval_ms, s.opacity) == (250, 0.5)
    assert isinstance(s.interval_ms, int)


def test_set_value_clamps_and_logs_r11(caplog: pytest.LogCaptureFixture) -> None:
    """R11: 50 ms becomes 100 ms, logged."""
    s = settings.defaults(PC)
    with caplog.at_level(logging.WARNING):
        assert settings.set_value(s, "interval_ms", 50)
    assert s.interval_ms == 100
    assert "settings: interval_ms 50 out of 100-10000, using 100" in caplog.text


def test_set_value_refuses_y_min_at_y_max(caplog: pytest.LogCaptureFixture) -> None:
    """y min at or above y max is refused, the settings stay as they were, logged."""
    s = settings.defaults(PC)
    with caplog.at_level(logging.WARNING):
        assert not settings.set_value(s, "y_min", 100)
        assert not settings.set_value(s, "y_max", 0)
    assert (s.y_min, s.y_max) == (0.0, 100.0)
    assert "settings: y_min 100.0 not below y_max 100.0, kept 0.0-100.0" in caplog.text
    assert "settings: y_min 0.0 not below y_max 0.0, kept 0.0-100.0" in caplog.text


def test_set_value_refuses_infinite(caplog: pytest.LogCaptureFixture) -> None:
    """An infinite number (typed "inf") is refused, logged."""
    s = settings.defaults(PC)
    with caplog.at_level(logging.WARNING):
        assert not settings.set_value(s, "x_range_s", float("inf"))
    assert s.x_range_s == 60
    assert "settings: x_range_s inf is not a number, kept 60" in caplog.text


def test_other_numbers_clamped() -> None:
    """x range, mean window and opacity are kept inside their limits."""
    s = settings.from_dict({"x_range_s": 1, "mean_window_s": 99999, "opacity": 0.1}, PC)
    assert (s.x_range_s, s.mean_window_s, s.opacity) == (10, 3600, 0.3)


@pytest.mark.parametrize("bad", ["fast", True, [1], None, float("nan"), float("inf")])
def test_wrong_type_gives_default_and_warning_r17(
    bad: object, caplog: pytest.LogCaptureFixture
) -> None:
    """R17: a value of the wrong type is replaced by the default, and logged."""
    with caplog.at_level(logging.WARNING, logger="perffloat.settings"):
        s = settings.from_dict({"interval_ms": bad, "on_top": "yes"}, PC)
    assert (s.interval_ms, s.on_top) == (1000, True)
    assert any(m.startswith("settings: interval_ms") for m in caplog.messages)
    assert any(m.startswith("settings: on_top") for m in caplog.messages)


@pytest.mark.parametrize("bad", [None, [], "text", 3])
def test_not_a_dict_gives_defaults_r17(bad: object, caplog: pytest.LogCaptureFixture) -> None:
    """R17: stored data that is not a dict gives the defaults, logged."""
    with caplog.at_level(logging.WARNING, logger="perffloat.settings"):
        assert settings.from_dict(bad, PC) == settings.defaults(PC)
    assert caplog.messages == ["settings: not a dict, using defaults"]


def test_missing_fields_filled_without_warning(caplog: pytest.LogCaptureFixture) -> None:
    """An empty dict (first run of a newer version) gives the defaults silently."""
    with caplog.at_level(logging.WARNING, logger="perffloat.settings"):
        assert settings.from_dict({}, PC) == settings.defaults(PC)
    assert caplog.messages == []


def test_y_range_upside_down_reset() -> None:
    """y_min not below y_max: both back to 0/100; each is kept inside 0-100."""
    s = settings.from_dict({"y_min": 80, "y_max": 20}, PC)
    assert (s.y_min, s.y_max) == (0.0, 100.0)
    s = settings.from_dict({"y_min": -10, "y_max": 50}, PC)
    assert (s.y_min, s.y_max) == (0.0, 50.0)


def test_mode_and_colour_checked() -> None:
    """An unknown mode gives full; a colour that is not #RRGGBB gives the default."""
    d = {"mode": "big", "metrics": [{"id": "cpu", "colour": "red"}]}
    s = settings.from_dict(d, PC)
    assert s.mode == "full"
    assert s.metrics[0].colour == "#3794FF"
    assert settings.from_dict({"mode": "bar"}, PC).mode == "bar"


def test_thresholds_checked() -> None:
    """warn above crit gives 80/95; values are kept inside 0-100."""
    d = {"metrics": [{"id": "cpu", "warn": 90, "crit": 70}, {"id": "ram", "warn": -5, "crit": 120}]}
    s = settings.from_dict(d, PC)
    cpu, ram = s.metrics[0], s.metrics[1]
    assert (cpu.warn, cpu.crit) == (80.0, 95.0)
    assert (ram.warn, ram.crit) == (0.0, 100.0)


def test_clamp_is_logged_r17(caplog: pytest.LogCaptureFixture) -> None:
    """R17 (S07 audit #4): a number outside its limits is clamped and the exact line is logged."""
    with caplog.at_level(logging.WARNING, logger="perffloat.settings"):
        settings.from_dict({"interval_ms": 50}, PC)
    assert caplog.messages == ["settings: interval_ms 50 out of 100-10000, using 100"]


def test_interval_is_a_whole_number() -> None:
    """250.6 ms becomes the int 251: Tk `after()` refuses a float."""
    value = settings.from_dict({"interval_ms": 250.6}, PC).interval_ms
    assert value == 251
    assert type(value) is int


def test_window_position_and_size_clamped() -> None:
    """x and y stay within +-32000, width at least 100 and height at least 20."""
    s = settings.from_dict({"x": 99999, "y": -99999, "width": 1, "height": 1}, PC)
    assert (s.x, s.y, s.width, s.height) == (32000, -32000, 100, 20)
    s = settings.from_dict({"width": 99999, "height": 99999}, PC)
    assert (s.width, s.height) == (10000, 10000)


def test_y_range_equal_reset_and_logged(caplog: pytest.LogCaptureFixture) -> None:
    """y_min equal to y_max is not a range: back to 0/100, logged."""
    with caplog.at_level(logging.WARNING, logger="perffloat.settings"):
        s = settings.from_dict({"y_min": 50, "y_max": 50}, PC)
    assert (s.y_min, s.y_max) == (0.0, 100.0)
    assert caplog.messages == ["settings: y_min 50.0 not below y_max 50.0, using 0-100"]


def test_thresholds_reset_logged(caplog: pytest.LogCaptureFixture) -> None:
    """warn above crit is logged; warn equal to crit is allowed and kept silently."""
    with caplog.at_level(logging.WARNING, logger="perffloat.settings"):
        settings.from_dict({"metrics": [{"id": "cpu", "warn": 90, "crit": 70}]}, PC)
    assert caplog.messages == ["settings: metrics cpu warn above crit, using 80/95"]
    caplog.clear()
    with caplog.at_level(logging.WARNING, logger="perffloat.settings"):
        s = settings.from_dict({"metrics": [{"id": "cpu", "warn": 90, "crit": 90}]}, PC)
    assert (s.metrics[0].warn, s.metrics[0].crit) == (90.0, 90.0)
    assert caplog.messages == []


def test_new_drive_appended_hidden_r3() -> None:
    """R3: a drive found since last run is added at the end, hidden."""
    old = settings.to_dict(settings.defaults(detect(["C:"], [("0x0_0x1", "NVIDIA")])))
    s = settings.from_dict(old, detect(["C:", "E:"], [("0x0_0x1", "NVIDIA")]))
    assert ids(s) == ["cpu", "gpu0", "disk_C", "ram", "disk_E"]
    assert not s.metrics[-1].visible


def test_new_gpu_appended_visible_r3() -> None:
    """R3: a GPU found since last run is added, shown."""
    old = settings.to_dict(settings.defaults(detect(["C:"], [])))
    s = settings.from_dict(old, detect(["C:"], [("0x0_0x1", "NVIDIA")]))
    assert ids(s)[-1] == "gpu0"
    assert s.metrics[-1].visible


def test_gone_gpu_dropped_and_order_kept() -> None:
    """A GPU no longer found is dropped; the stored order and choices stay."""
    d = settings.to_dict(settings.defaults(PC))
    d["metrics"] = list(reversed(d["metrics"]))
    d["metrics"][0]["visible"] = False  # ram
    s = settings.from_dict(d, detect(["C:", "D:"], [("0x0_0x1", "NVIDIA")]))
    assert ids(s) == ["ram", "disk_D", "disk_C", "gpu0", "cpu"]
    assert not s.metrics[0].visible


def test_missing_drive_keeps_its_choices_for_when_it_returns() -> None:
    """ISS-032: D: not found at one start is not shown, but saved back with its choices; found
    again at the next start, it comes back with them, at the end."""
    s = settings.defaults(PC)
    d_drive = s.metrics[4]
    d_drive.visible, d_drive.colour, d_drive.warn, d_drive.crit = True, "#123456", 40.0, 60.0
    without_d = settings.from_dict(settings.to_dict(s), detect(["C:"], PC_GPUS))
    assert "disk_D" not in ids(without_d)
    saved = settings.to_dict(without_d)
    back = settings.from_dict(saved, PC)
    assert ids(back) == ["cpu", "gpu0", "gpu1", "disk_C", "ram", "disk_D"]
    assert back.metrics[-1] == settings.MetricSetting("disk_D", True, "#123456", 40.0, 60.0)
    assert back.missing == []


def test_set_threshold_r10() -> None:
    """R10: a threshold is set inside 0-100; warn above crit and non-numbers are refused, logged."""
    m = settings.defaults(PC).metrics[0]
    assert settings.set_threshold(m, "warn", 50.0)
    assert settings.set_threshold(m, "crit", 150.0)
    assert (m.warn, m.crit) == (50.0, 100.0)


def test_threshold_warn_above_crit_refused(caplog: pytest.LogCaptureFixture) -> None:
    """Warning above critical: refused, unchanged, logged."""
    m = settings.defaults(PC).metrics[0]
    with caplog.at_level(logging.WARNING, logger="perffloat.settings"):
        assert not settings.set_threshold(m, "warn", 96.0)
        assert not settings.set_threshold(m, "crit", float("nan"))
    assert (m.warn, m.crit) == (80.0, 95.0)
    assert caplog.messages == [
        "settings: cpu warn 96.0 above crit 95.0, kept 80.0-95.0",
        "settings: cpu crit nan is not a number, kept 95.0",
    ]


def test_damaged_metric_entries_skipped(caplog: pytest.LogCaptureFixture) -> None:
    """Entries that are not dicts, have no known id, or repeat an id are skipped, logged."""
    d = {"metrics": ["cpu", {"id": 5}, {"id": "ram", "visible": False}, {"id": "ram"}]}
    with caplog.at_level(logging.WARNING, logger="perffloat.settings"):
        s = settings.from_dict(d, PC)
    assert ids(s) == ["ram", "cpu", "gpu0", "gpu1", "disk_C", "disk_D"]
    assert not s.metrics[0].visible
    assert len([m for m in caplog.messages if m.startswith("settings: metrics")]) == 3


def test_metrics_not_a_list_gives_default_list() -> None:
    """A metrics value that is not a list gives the detected metrics with defaults."""
    assert settings.from_dict({"metrics": "all"}, PC).metrics == settings.defaults(PC).metrics


def test_round_trip_through_file_r10_r14(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """R10 R14: every setting and the window state, saved then reloaded, come back the same."""
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    s = settings.defaults(PC)
    s.interval_ms, s.x_range_s, s.mean_window_s = 250, 120, 600
    s.y_min, s.y_max, s.opacity = 10.0, 90.0, 0.5
    s.start_with_windows, s.on_top, s.docked, s.mode = True, False, True, "compact"
    s.x, s.y, s.width, s.height = -1200, 40, 300, 420
    s.metrics.reverse()
    s.metrics[0].visible, s.metrics[0].colour = False, "#123456"
    s.metrics[0].warn, s.metrics[0].crit = 50.0, 70.0
    store.save_json("settings.json", settings.to_dict(s))
    assert settings.from_dict(store.load_json("settings.json") or {}, PC) == s


def test_corrupt_settings_file_gives_defaults_r17(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """R17: a damaged settings.json gives the defaults, is kept as .bad and logged."""
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    (tmp_path / "PerfFloat").mkdir()
    (tmp_path / "PerfFloat" / "settings.json").write_text('{"interval_ms": 2', encoding="utf-8")
    with caplog.at_level(logging.WARNING):
        s = settings.from_dict(store.load_json("settings.json") or {}, PC)
    assert s == settings.defaults(PC)
    assert (tmp_path / "PerfFloat" / "settings.json.bad").exists()
    assert caplog.messages == ["store: settings.json damaged, kept as settings.json.bad"]
