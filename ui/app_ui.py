import os
import shutil
import subprocess
import sys
import threading
from typing import List

from PyQt6.QtCore import Qt, QThread, pyqtSlot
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

from downloader import DownloadWorker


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
        self.folder_entry = QLineEdit(os.path.expanduser("~/Downloads"))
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

        self.picard_btn = QPushButton("🎧 OPEN IN PICARD")
        self.picard_btn.setObjectName("secondaryButton")
        self.picard_btn.clicked.connect(self.open_in_picard)

        actions.addWidget(self.download_btn)
        actions.addWidget(self.cancel_btn)
        actions.addWidget(self.picard_btn)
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
        download_folder = self.folder_entry.text()
        
        if not os.path.exists(download_folder):
            QMessageBox.warning(self, "Folder Error", "The download directory does not exist.")
            return

        try:
            subprocess.Popen(["picard", download_folder])
            self.status_label.setText("Launched MusicBrainz Picard...")
        except FileNotFoundError:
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
