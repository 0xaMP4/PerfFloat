<p align="center">
  <img src="assets/hero.png" width="100%" alt="PerfFloat. Your PC's vitals. Always on top. The full view with CPU, RAM, drive and GPU graphs, the compact view with four gauges, and the bar docked in the Windows taskbar.">
</p>

**PerfFloat** keeps an eye on your machine so you don't have to open Task Manager.
It shows **CPU, GPU, drive and RAM** usage as live graphs, gauges or a one-line bar,
in a small window that stays on top of everything, or sits right inside your taskbar.
It is **free** to use.

The interface is in English, with a **French translation** (Français) one click away.

---

## 01 / Download

Get the latest version from the **[Releases](https://github.com/0xaMP4/PerfFloat/releases/latest)** page:

| System | File | Notes |
| --- | --- | --- |
| Windows 10 | `PerfFloat.exe` | One file, nothing to install, no administrator rights |

1. **Copy `PerfFloat.exe` to a folder you keep**, for example `C:\Programs\PerfFloat\`.
2. **Double-click it.** It takes 2 to 3 seconds to appear.
3. **To start it with Windows**, click the gear and tick *Start with Windows*.

> **Not code-signed.** Windows may show "Windows protected your PC": choose *More info*,
> then *Run anyway*.

PerfFloat is built and tested on Windows 10. Windows 11 is not tested yet, and docking into the
taskbar is turned off there: the bar stays a floating window.

Updating: close PerfFloat, replace the file with the new one. Your settings and graph history are kept.

## 02 / What it does

- **Live usage of your whole machine**: CPU, every GPU, every drive letter (C:, D:...) and RAM,
  each with its current value and its average over the last minutes.
- **Three views**: full graphs, compact gauges, or a one-line bar. One button switches between them.
- **Always on top**, or not: the pin button decides. It hides by itself while a fullscreen game
  or video plays on its screen, and comes back afterwards.
- **Docks into the taskbar**: the bar can sit inside the Windows taskbar, next to the clock,
  like part of Windows. If Explorer restarts, PerfFloat docks again by itself.
- **Warning colours**: a value turns orange past its *warning* level and red past its *critical*
  level (80 % and 95 % by default, set per metric).
- **Yours to arrange**: show or hide each metric, rename it, change its colour and order, set the
  window's opacity and size (50 to 200 %). Drag the window anywhere: it opens there next time.
- **Light**: one small window, one reading per second by default, nothing sent anywhere.
  It only reads Windows' own performance counters.

## 03 / Three views

<table>
  <tr>
    <td align="center" valign="top"><img src="assets/screenshots/full.png" width="300" alt="Full view: a graph per metric with its average and current value"><br><sub><b>Full</b>: a graph per metric, with its average and current value</sub></td>
    <td align="center" valign="top"><img src="assets/screenshots/compact.png" width="210" alt="Compact view: one gauge per metric"><br><sub><b>Compact</b>: one gauge per metric; the tick marks the average</sub></td>
  </tr>
  <tr>
    <td colspan="2" align="center"><img src="assets/screenshots/bar.png" alt="Bar view: current value then average for each metric, on one line"><br><sub><b>Bar</b>: current value, then average, on one line. Its buttons show when the mouse is over it.</sub></td>
  </tr>
</table>

These shots are at size 200 %. The full and compact views follow the *Size* setting; the bar keeps its own size.

### The buttons

| Button | What it does |
| --- | --- |
| ⇄ | Switch view: full → compact → bar → full |
| Pin | Keep the window on top of other windows, or not |
| ▭ | Dock the bar into the taskbar, or take it out |
| ⚙ | Open the settings (full and compact views) |
| × | Close PerfFloat. Settings and history are saved. |

## 04 / Docked in the taskbar

<p align="center">
  <img src="assets/screenshots/docked.png" alt="The bar docked in the Windows taskbar, left of the system tray and the clock">
</p>

Press the dock button in any view: the bar moves into the taskbar, left of the system tray.
When the taskbar is too short for one line, the bar switches to two lines.
Press the button again to take it out: you get back the view you docked from.

Docking needs the taskbar at the bottom or the top of the screen. When the taskbar is on a side,
or there is no room, the bar simply stays floating.

## 05 / Settings

<p align="center">
  <img src="assets/screenshots/settings.png" width="480" alt="The settings window: graph, metrics, window and language settings">
</p>

A typed value is taken when you press Enter or leave the field; every change shows at once and is saved.

| Setting | What it changes | Range |
| --- | --- | --- |
| Update interval | Time between two readings, in milliseconds. Below 1 s, PerfFloat warns that it uses more CPU. | 100 to 10 000 ms |
| Time shown | How many seconds the graphs show | 10 s to 1 h |
| Graph bottom / top | The part of 0-100 % the graphs show, to zoom on a range | 0 to 100 % |
| Average over | The time the average is worked out over | 1 min to 1 h |
| Metrics | Show or hide each one, rename it (*Default name* puts the original back), pick its colour, move it up or down, set its warning and critical levels | |
| Opacity | How see-through the window is | 30 to 100 % |
| Size | The size of the full and compact views | 50 to 200 % |
| Language | *Automatic* follows Windows (French on a French Windows, English otherwise), or pick one | |
| Start with Windows | Starts PerfFloat when you sign in | |

## 06 / Good to know

- **Drives next to Task Manager.** PerfFloat shows each drive letter, Task Manager each physical
  disk. Two letters on one disk can each read lower than Task Manager's value for that disk.
- **GPU numbers** follow the order Windows' graphics driver uses, which can be the reverse of
  Task Manager's on a laptop with two GPUs.
- **Only one copy runs at a time.** Starting a second one does nothing.
- **A leftover `_MEI` folder.** While it runs, PerfFloat unpacks itself into a `_MEI...` folder
  in `%TEMP%` and removes it on close. If it is stopped hard (Task Manager's *End task*, a power
  cut), the folder stays, about 26 MB. When PerfFloat is not running, it can be deleted safely.

## 07 / Where settings live

`%LOCALAPPDATA%\PerfFloat` (type it in the Explorer address bar):

| File | What it holds |
| --- | --- |
| `settings.json` | Your choices and the window's place |
| `history.json` | The graphs' past values, saved every minute and on close |
| `perffloat.log` | What happened; useful when something goes wrong |

A damaged file is set aside (`.bad`) and PerfFloat starts from the defaults.
To start again from scratch, close PerfFloat and delete the folder.

**To remove PerfFloat**: untick *Start with Windows*, close it, delete `PerfFloat.exe` and the
`%LOCALAPPDATA%\PerfFloat` folder.

## 08 / Build it yourself

You need Windows and Python 3.12.

```powershell
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install -r requirements-dev.txt

# Run from source
$env:PYTHONPATH = "src"; .venv\Scripts\python -m perffloat

# Build dist\PerfFloat.exe
powershell -ExecutionPolicy Bypass -File scripts\build.ps1

# Run the tests
.venv\Scripts\python -m pytest
```

The tests open real windows and some briefly dock into your taskbar: leave the mouse still
while they run. `python -m perffloat --log-samples` writes every reading to the log, once a second.

## 09 / Project layout

| Path | What it is |
| --- | --- |
| `src/perffloat/` | The app: counters, metrics, history, settings, texts (English and French) |
| `src/perffloat/ui/` | The windows: overlay, the three views, docking, settings window |
| `tests/` | The automated tests (pytest) |
| `scripts/` | `build.ps1` builds the .exe; `capture.ps1` and `measure.ps1` take screenshots and measure CPU and memory use |
| `assets/` | App icon, README banner and screenshots |
| `LICENSE`, `THIRD-PARTY-NOTICES.md`, `licenses/` | Freeware licence and third-party licences |

## 10 / Licence

PerfFloat is **freeware** by 0xA:

- free to use, on any number of computers, at home or at work;
- you may share the official, unmodified `PerfFloat.exe`, free of charge;
- you may not sell it, distribute modified versions, or reuse its name for another product.

Full terms: [`LICENSE`](LICENSE). Python and Tcl/Tk, bundled in the .exe, keep their own
licences: see [`THIRD-PARTY-NOTICES.md`](THIRD-PARTY-NOTICES.md).

---

<sub>PerfFloat 0.1.0 · © 2026 0xA · Freeware</sub>
