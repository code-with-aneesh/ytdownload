import os
import re
import shutil
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import List

import yt_dlp
from PyQt6.QtCore import QObject, Qt, QThread, pyqtSignal, pyqtSlot
from PyQt6.QtWidgets import (
    QApplication,
    QComboBox,
    QFileDialog,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)


def clean_music_filenames(filename):
    """Clean music filenames by removing common fluff from YouTube downloads."""
    # Normalize weird Unicode separators to standard hyphen spacing.
    filename = filename.replace('｜', ' - ').replace('|', ' - ')
    filename = filename.replace('：', ' - ').replace(':', ' - ')

    # 1. Bracketed Fluff
    bracket_fluff = r'(?i)[\[\(]\s*(?:offi?cial|audio|video|visualizer|lyrics?|m[_\/⧸]v|sub|youtube\s*edit\s*ver\.?)\s*[\]\)]'
    cleaned = re.sub(bracket_fluff, '', filename)

    # 2. Phrase Fluff
    phrase_fluff = r'(?i)\b(?:offi?cial(?:\s+(?:hd|4k|8k))?(?:\s*music)?(?:\s*(?:video|audio|visualizer))?|lyric(?:al)?(?:\s*video)?|video\s*lyrics?|music\s*video|music\s*clip|full\s+(?:song|video|audio)(?:\s+song)?|video\s+song|lyrics?|m[_\/⧸]v|youtube\s*edit\s*ver\.?)\b'
    cleaned = re.sub(phrase_fluff, '', cleaned)

    # 3. Artifact Cleanup
    cleaned = re.sub(r'[\[\(\{]\s*[\]\)\}]', '', cleaned)
    cleaned = re.sub(r'\s{2,}', ' ', cleaned)
    cleaned = re.sub(r'(?:[-_｜|：:]\s*)+(?=\.)', '', cleaned)
    cleaned = re.sub(r'^[\s\-_｜|：:]+', '', cleaned)
    cleaned = re.sub(r'\s+\.', '.', cleaned)

    # 4. Final sweep for hanging hyphens caused by the new replacements.
    cleaned = re.sub(r'\s*-\s*-\s*', ' - ', cleaned)
    cleaned = re.sub(r'\s*-\s*(?=\.)', '', cleaned)

    return cleaned.strip()


def clean_downloaded_files(folder_path, downloaded_files):
    """Rename only files downloaded in the current batch."""
    if not os.path.exists(folder_path) or not downloaded_files:
        return []

    renamed_files = []
    seen = set()
    for filename in downloaded_files:
        if filename in seen:
            continue
        seen.add(filename)

        old_filepath = os.path.join(folder_path, filename)

        if os.path.isfile(old_filepath) and not filename.endswith('.m3u'):
            cleaned_name = clean_music_filenames(filename)

            if filename != cleaned_name:
                new_filepath = os.path.join(folder_path, cleaned_name)
                try:
                    os.rename(old_filepath, new_filepath)
                    renamed_files.append((filename, cleaned_name))
                except Exception as e:
                    print(f"Error renaming {filename}: {e}")
    
    return renamed_files


def write_playlist_m3u(folder_path, playlist_name, playlist_files):
    """Write a playlist m3u containing only files downloaded for that playlist."""
    if not os.path.exists(folder_path) or not playlist_files:
        return

    unique_files = []
    seen = set()
    for filename in playlist_files:
        if filename in seen:
            continue
        seen.add(filename)
        unique_files.append(filename)

    if not unique_files:
        return

    safe_name = "".join(char for char in str(playlist_name) if char not in '<>:"/\\|?*').strip() or "playlist"
    m3u_path = os.path.join(folder_path, f"{safe_name}.m3u")

    with open(m3u_path, 'w', encoding='utf-8') as m3u_file:
        m3u_file.write("#EXTM3U\n")
        for filename in unique_files:
            m3u_file.write(f"{filename}\n")


class DownloadWorker(QObject):
    status_changed = pyqtSignal(str)
    progress_changed = pyqtSignal(float)
    finished_batch = pyqtSignal(int, int, list, bool)
    critical_error = pyqtSignal(str)

    # Configuration constants
    MAX_WORKERS = 5  # Parallel downloads (3-5 recommended)
    CONCURRENT_FRAGMENTS = 8  # Fragment download parallelism
    FILENAME_MAX_LENGTH = 30
    FILENAME_TRUNCATE_AT = 27

    def __init__(self, urls: List[str], folder: str, output_format: str, cancel_event: threading.Event):
        super().__init__()
        self.urls = urls
        self.folder = folder
        self.output_format = output_format
        self.cancel_event = cancel_event

    def _collect_downloaded_filenames(self, info: dict, ydl: yt_dlp.YoutubeDL) -> List[str]:
        if not isinstance(info, dict):
            return []

        raw_entries = info.get("entries")
        entries = raw_entries if isinstance(raw_entries, list) else [info]

        filenames: List[str] = []
        seen = set()

        for entry in entries:
            if not isinstance(entry, dict):
                continue

            filepath = None
            requested_downloads = entry.get("requested_downloads") or []
            if requested_downloads and isinstance(requested_downloads[0], dict):
                filepath = requested_downloads[0].get("filepath")

            if not filepath:
                filepath = entry.get("_filename")

            if not filepath:
                try:
                    filepath = ydl.prepare_filename(entry)
                except Exception:
                    filepath = None

            if not filepath:
                continue

            filename_only = os.path.basename(filepath)
            if filename_only and filename_only not in seen:
                filenames.append(filename_only)
                seen.add(filename_only)

        return filenames

    def _extract_playlist_name(self, info: dict):
        if not isinstance(info, dict):
            return None

        entries = info.get("entries")
        if info.get("_type") == "playlist" and isinstance(entries, list):
            return info.get("title") or info.get("id") or "playlist"

        return None

    @pyqtSlot()
    def run(self):
        total = len(self.urls)
        success_count = 0
        errors: List[str] = []
        batch_downloaded_files: List[str] = []
        playlist_to_files = {}

        try:
            # Use ThreadPoolExecutor for parallel downloads
            with ThreadPoolExecutor(max_workers=self.MAX_WORKERS) as executor:
                # Submit all download tasks
                future_to_index = {
                    executor.submit(self.download_single, url): (index, url)
                    for index, url in enumerate(self.urls, 1)
                }

                # Process completed downloads as they finish
                for future in as_completed(future_to_index):
                    if self.cancel_event.is_set():
                        # Cancel remaining tasks
                        executor.shutdown(wait=False)
                        self.status_changed.emit("Batch cancelled by user.")
                        break

                    index, url = future_to_index[future]
                    try:
                        downloaded_files, playlist_name = future.result()  # Raises exception if download failed
                        if downloaded_files:
                            batch_downloaded_files.extend(downloaded_files)
                            if playlist_name:
                                playlist_to_files.setdefault(playlist_name, []).extend(downloaded_files)
                        success_count += 1
                    except Exception as exc:
                        # Skip this URL and continue with others
                        print(f"Error on {url}: {exc}")
                        errors.append(f"Item {index}: {str(exc)[:100]}")

            # Clean up only files downloaded in this batch
            self.status_changed.emit("Cleaning up filenames...")
            renamed = clean_downloaded_files(self.folder, batch_downloaded_files)
            if renamed:
                self.status_changed.emit(f"Cleaned {len(renamed)} filename(s).")

            rename_map = dict(renamed)

            for playlist_name, files in playlist_to_files.items():
                final_playlist_files = [rename_map.get(name, name) for name in files]
                write_playlist_m3u(self.folder, playlist_name, final_playlist_files)

            self.finished_batch.emit(success_count, total, errors, self.cancel_event.is_set())

        except Exception as exc:
            self.critical_error.emit(f"Critical Error: {exc}")

    def download_single(self, url: str):
        is_music_url = "music.youtube.com" in url.lower()

        def progress_hook(data):
            if self.cancel_event.is_set():
                raise Exception("Download cancelled by user")

            status = data.get("status")
            if status == "downloading":
                try:
                    total_bytes = data.get("total_bytes") or data.get("total_bytes_estimate")
                    downloaded_bytes = data.get("downloaded_bytes", 0)

                    if total_bytes:
                        percentage = (downloaded_bytes / total_bytes) * 100
                        self.progress_changed.emit(percentage)

                    percent_str = data.get("_percent_str", "N/A")
                    speed_str = data.get("_speed_str", "N/A")
                    filename = os.path.basename(data.get("filename", "Unknown"))
                    if len(filename) > self.FILENAME_MAX_LENGTH:
                        filename = filename[:self.FILENAME_TRUNCATE_AT] + "..."

                    self.status_changed.emit(f"Downloading: {filename}   {percent_str} @ {speed_str}")
                except Exception as exc:
                    print(f"Progress Error: {exc}")

            elif status == "finished":
                if is_music_url:
                    format_str = "M4A audio"
                else:
                    format_str = "Native audio" if self.output_format == "mp3" else "video"
                self.status_changed.emit(f"Download finished ({format_str}).")
                self.progress_changed.emit(100)

        options = {
            "outtmpl": "%(title)s.%(ext)s",
            "paths": {"home": self.folder},
            "progress_hooks": [progress_hook],
            "nocheckcertificate": True,
            "ignoreerrors": True,  # Skip unavailable videos in playlists, continue processing
            "quiet": True,
            "no_warnings": True,
            "concurrent_fragment_downloads": self.CONCURRENT_FRAGMENTS,  # Enable fast fragment downloads
        }

        if self.output_format == "mp3" or is_music_url:
            # Use native audio formats (faster - minimizes conversion)
            # Tries m4a first, then webm, then any audio
            options["format"] = "bestaudio[ext=m4a]/bestaudio[ext=webm]/bestaudio/best"
        else:
            options["format"] = "bestvideo[ext=mp4]+bestaudio[ext=m4a]/bestvideo+bestaudio[ext=webm]/best[ext=mp4]/best"

        with yt_dlp.YoutubeDL(options) as ydl:
            info = ydl.extract_info(url, download=True)
            downloaded_files = self._collect_downloaded_filenames(info, ydl)
            playlist_name = self._extract_playlist_name(info)
            return downloaded_files, playlist_name


class YouTubeDownloaderApp(QMainWindow):
    def __init__(self):
        super().__init__()

        self.setWindowTitle("Batch YouTube Downloader (2.0)")
        self.setMinimumSize(600, 500)

        self.is_downloading = False
        self.cancel_event = threading.Event()
        self.ffmpeg_available = self.check_ffmpeg()

        self.download_thread: QThread | None = None
        self.worker: DownloadWorker | None = None

        self.setup_ui()
        self.apply_dark_theme()

    def check_ffmpeg(self) -> bool:
        return shutil.which("ffmpeg") is not None

    def setup_ui(self):
        central = QWidget()
        self.setCentralWidget(central)

        main_layout = QVBoxLayout(central)
        main_layout.setContentsMargins(25, 25, 25, 25)
        main_layout.setSpacing(12)

        header_row = QHBoxLayout()
        title = QLabel("YT to MP3")
        title.setObjectName("titleLabel")
        subtitle = QLabel("Batch Audio Brownloader")
        subtitle.setObjectName("subTitleLabel")
        header_row.addWidget(title)
        header_row.addWidget(subtitle)
        header_row.addStretch()
        main_layout.addLayout(header_row)

        if not self.ffmpeg_available:
            ffmpeg_warn = QLabel("ℹ️ FFmpeg not found (MP3 conversion unavailable, using native audio format).")
            ffmpeg_warn.setObjectName("warningLabel")
            main_layout.addWidget(ffmpeg_warn)

        folder_group = QGroupBox("Download Location")
        folder_layout = QHBoxLayout(folder_group)
        self.folder_entry = QLineEdit("/home/aneesh/Downloads")
        self.folder_entry.setReadOnly(True)
        self.folder_entry.setObjectName("folderEntry")
        browse_btn = QPushButton("📂 Browse")
        browse_btn.setObjectName("secondaryButton")
        browse_btn.clicked.connect(self.select_directory)
        folder_layout.addWidget(self.folder_entry)
        folder_layout.addWidget(browse_btn)
        main_layout.addWidget(folder_group)

        input_header = QHBoxLayout()
        input_label = QLabel("YouTube Links (one per line)")
        input_label.setObjectName("sectionLabel")
        clear_btn = QPushButton("Clear")
        clear_btn.setObjectName("smallButton")
        clear_btn.clicked.connect(self.clear_links)
        input_header.addWidget(input_label)
        input_header.addStretch()

        self.format_combo = QComboBox()
        self.format_combo.setObjectName("formatCombo")
        self.format_combo.addItems(["MP3", "MP4"])
        self.format_combo.currentTextChanged.connect(self.update_download_button_state)
        input_header.addWidget(self.format_combo)

        input_header.addWidget(clear_btn)
        main_layout.addLayout(input_header)

        self.url_text = QPlainTextEdit()
        self.url_text.setPlaceholderText("https://youtube.com/watch?v=...")
        self.url_text.setObjectName("urlEditor")
        main_layout.addWidget(self.url_text, stretch=1)

        self.status_label = QLabel("Ready")
        self.status_label.setObjectName("statusLabel")
        main_layout.addWidget(self.status_label)

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setTextVisible(False)
        self.progress.setObjectName("progressBar")
        main_layout.addWidget(self.progress)

        actions = QHBoxLayout()
        self.download_btn = QPushButton("⬇ START DOWNLOAD")
        self.download_btn.setObjectName("accentButton")
        self.download_btn.setEnabled(self.ffmpeg_available)
        self.download_btn.clicked.connect(self.start_download_thread)

        self.cancel_btn = QPushButton("CANCEL")
        self.cancel_btn.setObjectName("dangerButton")
        self.cancel_btn.setEnabled(False)
        self.cancel_btn.clicked.connect(self.cancel_download)

        # --- NEW PICARD BUTTON ---
        self.picard_btn = QPushButton("🎧 OPEN IN PICARD")
        self.picard_btn.setObjectName("secondaryButton")
        self.picard_btn.clicked.connect(self.open_in_picard)
        # -------------------------

        actions.addWidget(self.download_btn)
        actions.addWidget(self.cancel_btn)
        actions.addWidget(self.picard_btn) # Added to layout
        main_layout.addLayout(actions)

        footer = QLabel("Powered by yt-dlp")
        footer.setObjectName("footerLabel")
        footer.setAlignment(Qt.AlignmentFlag.AlignRight)
        main_layout.addWidget(footer)
        self.update_download_button_state()

    def apply_dark_theme(self):
        self.setStyleSheet(
            """
            QMainWindow, QWidget {
                background-color: #2e3440;
                color: #d8dee9;
                font-family: 'Segoe UI';
                font-size: 11pt;
            }
            QGroupBox {
                border: 1px solid #4c566a;
                border-radius: 8px;
                margin-top: 8px;
                padding-top: 12px;
            }
            QGroupBox::title {
                color: #88c0d0;
                left: 10px;
                padding: 0 5px;
            }
            QLabel#titleLabel {
                color: #88c0d0;
                font-size: 24pt;
                font-weight: 700;
            }
            QLabel#subTitleLabel {
                color: #d8dee9;
                padding-top: 12px;
            }
            QLabel#warningLabel {
                color: #bf616a;
                font-weight: 700;
            }
            QLabel#sectionLabel {
                font-weight: 700;
            }
            QLabel#statusLabel {
                color: #88c0d0;
                font-family: Consolas;
                font-size: 10pt;
            }
            QLabel#footerLabel {
                color: #434c5e;
                font-size: 8pt;
            }
            QLineEdit#folderEntry, QPlainTextEdit#urlEditor {
                background-color: #3b4252;
                color: #eceff4;
                border: none;
                border-radius: 6px;
                padding: 8px;
                selection-background-color: #4c566a;
            }
            QPlainTextEdit#urlEditor {
                font-family: Consolas;
                font-size: 11pt;
            }
            QComboBox#formatCombo {
                background-color: #3b4252;
                color: #eceff4;
                border: none;
                border-radius: 6px;
                padding: 6px 10px;
                min-width: 90px;
            }
            QComboBox#formatCombo::drop-down {
                border: none;
            }
            QProgressBar#progressBar {
                background-color: #3b4252;
                border: none;
                border-radius: 4px;
                min-height: 6px;
                max-height: 6px;
            }
            QProgressBar#progressBar::chunk {
                background-color: #88c0d0;
                border-radius: 4px;
            }
            QPushButton {
                border: none;
                border-radius: 6px;
                padding: 8px 12px;
            }
            QPushButton#accentButton {
                background-color: #5e81ac;
                color: white;
                font-weight: 700;
            }
            QPushButton#accentButton:hover {
                background-color: #81a1c1;
            }
            QPushButton#accentButton:disabled {
                background-color: #4c566a;
                color: #d8dee9;
            }
            QPushButton#secondaryButton {
                background-color: #3b4252;
                color: #eceff4;
            }
            QPushButton#secondaryButton:hover {
                background-color: #434c5e;
            }
            QPushButton#dangerButton {
                background-color: #bf616a;
                color: white;
                font-weight: 700;
            }
            QPushButton#dangerButton:hover {
                background-color: #d08770;
            }
            QPushButton#dangerButton:disabled {
                background-color: #4c566a;
                color: #d8dee9;
            }
            QPushButton#smallButton {
                background-color: transparent;
                color: #4c566a;
                font-size: 9pt;
            }
            QPushButton#smallButton:hover {
                color: #bf616a;
            }
            """
        )

    def clear_links(self):
        self.url_text.clear()

    def select_directory(self):
        folder = QFileDialog.getExistingDirectory(self, "Select Download Folder", self.folder_entry.text())
        if folder:
            self.folder_entry.setText(folder)

    def cancel_download(self):
        if self.is_downloading:
            self.cancel_event.set()
            self.status_label.setText("Cancelling after current download...")
            self.cancel_btn.setEnabled(False)

    def open_in_picard(self):
        """Launches MusicBrainz Picard and opens the current download directory."""
        download_folder = self.folder_entry.text()
        
        if not os.path.exists(download_folder):
            QMessageBox.warning(self, "Folder Error", "The download directory does not exist.")
            return

        try:
            # subprocess.Popen launches the app in the background without freezing your UI
            # We pass the download_folder so Picard opens it automatically
            subprocess.Popen(["picard", download_folder])
            self.status_label.setText("Launched MusicBrainz Picard...")
        except FileNotFoundError:
            # If Picard isn't installed or isn't in the system PATH
            QMessageBox.warning(
                self, 
                "Picard Not Found", 
                "MusicBrainz Picard is not installed.\n\nPlease install it using:\nsudo dnf install picard"
            )
        except Exception as e:
            QMessageBox.critical(self, "Launch Error", f"Could not launch Picard: {e}")

    def start_download_thread(self):
        if self.is_downloading:
            return

        raw_text = self.url_text.toPlainText()
        urls = [line.strip() for line in raw_text.splitlines() if line.strip()]
        if not urls:
            QMessageBox.warning(self, "Input Error", "Please enter at least one URL.")
            return

        self.is_downloading = True
        self.cancel_event.clear()
        self.download_btn.setEnabled(False)
        self.cancel_btn.setEnabled(True)
        self.url_text.setReadOnly(True)
        self.progress.setValue(0)

        self.download_thread = QThread(self)
        selected_format = self.format_combo.currentText().lower()
        self.worker = DownloadWorker(urls, self.folder_entry.text(), selected_format, self.cancel_event)
        self.worker.moveToThread(self.download_thread)

        self.download_thread.started.connect(self.worker.run)
        self.worker.progress_changed.connect(self.on_progress_changed)
        self.worker.status_changed.connect(self.on_status_changed)
        self.worker.finished_batch.connect(self.on_batch_complete)
        self.worker.critical_error.connect(self.on_critical_error)

        self.worker.finished_batch.connect(self.download_thread.quit)
        self.worker.critical_error.connect(self.download_thread.quit)
        self.download_thread.finished.connect(self.cleanup_thread)

        self.download_thread.start()

    @pyqtSlot(float)
    def on_progress_changed(self, value: float):
        self.progress.setValue(int(max(0, min(100, value))))

    @pyqtSlot(str)
    def on_status_changed(self, message: str):
        self.status_label.setText(message)

    @pyqtSlot(str)
    def on_critical_error(self, message: str):
        self.status_label.setText(message)
        self.finish_ui_state()

    @pyqtSlot(int, int, list, bool)
    def on_batch_complete(self, success: int, total: int, errors: List[str], cancelled: bool):
        self.finish_ui_state()
        self.progress.setValue(100)
        self.status_label.setText(f"Done. {success}/{total} successful.")

        msg_body = f"Batch processing complete.\nSuccessfully downloaded: {success}/{total}"
        if cancelled:
            msg_body += "\n(Cancelled by user)"

        if errors:
            msg_body += "\n\nErrors encountered:\n" + "\n".join(errors[:5])
            if len(errors) > 5:
                msg_body += f"\n... and {len(errors) - 5} more error(s)."
            QMessageBox.warning(self, "Completed with Errors", msg_body)
        else:
            QMessageBox.information(self, "Success", msg_body)

    def finish_ui_state(self):
        self.is_downloading = False
        self.update_download_button_state()
        self.cancel_btn.setEnabled(False)
        self.url_text.setReadOnly(False)

    def update_download_button_state(self):
        if self.is_downloading:
            return
        selected_format = self.format_combo.currentText().lower()
        can_download = selected_format == "mp4" or self.ffmpeg_available
        self.download_btn.setEnabled(can_download)

    @pyqtSlot()
    def cleanup_thread(self):
        if self.worker is not None:
            self.worker.deleteLater()
            self.worker = None
        if self.download_thread is not None:
            self.download_thread.deleteLater()
            self.download_thread = None


if __name__ == "__main__":
    app = QApplication(sys.argv)
    window = YouTubeDownloaderApp()
    window.show()
    sys.exit(app.exec())