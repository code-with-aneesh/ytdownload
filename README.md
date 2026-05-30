YT Downloader
==============

Simple GUI batch YouTube downloader built with PyQt6 and yt-dlp.

Summary
-------
- Launcher: main.py (imports the UI from the `ui` package)
- UI: ui/app_ui.py — `YouTubeDownloaderApp` window and widgets
- Worker + helpers: downloader.py — download logic, filename cleaning, and playlist writing

Features
--------
- Batch download multiple YouTube links (one per line).
- Choose output: `MP3` (requires `ffmpeg`) or `MP4`.
- Automatic detection of `ffmpeg` with sensible fallback to native audio formats.
- Parallel downloads with a configurable worker pool for faster batch processing.
- Real-time progress, status messages, and cancellation support from the UI.
- Filename cleaning to remove common YouTube fluff and produce tidy file names.
- Playlist `.m3u` generation for playlists processed in a batch.
- "Open in Picard" integration to launch MusicBrainz Picard on the download folder.
- Dark-themed PyQt6 UI with responsive layout and controls.
- Robust error handling: skips unavailable videos in playlists and reports errors after the batch.

Requirements
------------
- Python 3.10+
- PyQt6
- yt-dlp

Quick install (recommended inside a virtualenv):

```bash
python -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install PyQt6 yt-dlp
```

Run (development)
-----------------
```bash
python main.py
```

Build (PyInstaller)
-------------------
Recommended PyInstaller command (bundles PyQt6 and yt-dlp submodules):

```bash
pyinstaller --noconfirm --windowed --onefile --name yt-downloader \
  --collect-all PyQt6 --collect-submodules yt_dlp main.py
```

If PyInstaller reports missing modules, add hidden imports for local modules:

```bash
pyinstaller --noconfirm --windowed --onefile --name yt-downloader \
  --collect-all PyQt6 --collect-submodules yt_dlp \
  --hidden-import ui.app_ui --hidden-import downloader main.py
```

If `ui/` contains non-Python resources, include them with `--add-data`:

```bash
pyinstaller ... --add-data "ui:ui" main.py
```

Notes
-----
- The GUI will attempt to use `ffmpeg` (if installed) for MP3 conversion; when not present the app falls back to native audio formats.
- The app exposes a "Open in Picard" button that launches MusicBrainz Picard if it's installed on the system.
- The code is packaged as a simple app: `main.py` is the launcher, `ui/app_ui.py` contains the UI, and `downloader.py` contains the download logic.

Troubleshooting
---------------
- If the packaged app misses imports, re-run PyInstaller with `--hidden-import` for the reported modules.
- For UI resource issues, include the `ui` folder via `--add-data "ui:ui"`.
- If MP3 conversion fails, ensure `ffmpeg` is on PATH and re-run the app.

Issues / Contributions
---------------------
Feel free to file issues or open PRs. For packaging help, include the PyInstaller log/errors so missing imports can be added to the spec or command line.
