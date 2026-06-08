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
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
    QFrame,
)

# Assuming this is in your local directory
from downloader import DownloadWorker


class YouTubeDownloaderApp(QMainWindow):
    def __init__(self):
        super().__init__()

        self.setWindowTitle("YouTube Downloader")
        self.setMinimumSize(700, 480)

        self.is_downloading = False
        self.cancel_event = threading.Event()
        self.ffmpeg_available = self.check_ffmpeg()

        self.download_thread: QThread | None = None
        self.worker: DownloadWorker | None = None

        self.setup_ui()
        self.apply_mocha_theme()

    def check_ffmpeg(self) -> bool:
        return shutil.which("ffmpeg") is not None

    def setup_ui(self):
        central = QWidget()
        self.setCentralWidget(central)

        main_layout = QVBoxLayout(central)
        main_layout.setContentsMargins(40, 40, 40, 40)
        main_layout.setSpacing(24)

        # --- HEADER ---
        header_layout = QVBoxLayout()
        header_layout.setSpacing(4)
        
        title = QLabel("Media Downloader")
        title.setObjectName("titleLabel")
        header_layout.addWidget(title)
        
        subtitle = QLabel("High-fidelity audio extraction via yt-dlp")
        subtitle.setObjectName("subTitleLabel")
        header_layout.addWidget(subtitle)
        
        main_layout.addLayout(header_layout)

        if not self.ffmpeg_available:
            ffmpeg_warn = QLabel("FFmpeg missing. MP3 conversion disabled; falling back to native format.")
            ffmpeg_warn.setObjectName("warningLabel")
            main_layout.addWidget(ffmpeg_warn)

        # --- MAIN INPUT AREA ---
        self.url_entry = QLineEdit()
        self.url_entry.setPlaceholderText("Paste YouTube URL here...")
        self.url_entry.setObjectName("urlEditor")
        self.url_entry.setClearButtonEnabled(True)
        main_layout.addWidget(self.url_entry)

        # --- SETTINGS CARD ---
        settings_card = QFrame()
        settings_card.setObjectName("cardContainer")
        settings_layout = QVBoxLayout(settings_card)
        settings_layout.setContentsMargins(20, 20, 20, 20)
        settings_layout.setSpacing(16)

        # Folder Selection Row
        folder_row = QHBoxLayout()
        folder_label = QLabel("Destination:")
        folder_label.setObjectName("sectionLabel")
        folder_label.setFixedWidth(90)
        
        self.folder_entry = QLineEdit(os.path.expanduser("~/Downloads"))
        self.folder_entry.setReadOnly(True)
        self.folder_entry.setObjectName("folderEntry")
        
        browse_btn = QPushButton("Browse")
        browse_btn.setObjectName("secondaryButton")
        browse_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        browse_btn.clicked.connect(self.select_directory)
        
        folder_row.addWidget(folder_label)
        folder_row.addWidget(self.folder_entry)
        folder_row.addWidget(browse_btn)
        settings_layout.addLayout(folder_row)

        # Format Selection Row
        format_row = QHBoxLayout()
        format_label = QLabel("Format:")
        format_label.setObjectName("sectionLabel")
        format_label.setFixedWidth(90)
        
        self.format_combo = QComboBox()
        self.format_combo.setObjectName("formatCombo")
        self.format_combo.addItems(["MP3", "MP4"])
        self.format_combo.currentTextChanged.connect(self.update_download_button_state)
        
        format_row.addWidget(format_label)
        format_row.addWidget(self.format_combo)
        format_row.addStretch()
        settings_layout.addLayout(format_row)

        main_layout.addWidget(settings_card)

        main_layout.addStretch()

        # --- PROGRESS & STATUS ---
        status_layout = QVBoxLayout()
        status_layout.setSpacing(8)
        
        status_header = QHBoxLayout()
        self.status_label = QLabel("Awaiting input...")
        self.status_label.setObjectName("statusLabel")
        status_header.addWidget(self.status_label)
        status_header.addStretch()
        
        status_layout.addLayout(status_header)

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setTextVisible(False)
        self.progress.setObjectName("progressBar")
        status_layout.addWidget(self.progress)
        
        main_layout.addLayout(status_layout)

        # --- ACTIONS ---
        actions_layout = QHBoxLayout()
        actions_layout.setSpacing(12)

        self.picard_btn = QPushButton("Open in Picard")
        self.picard_btn.setObjectName("ghostButton")
        self.picard_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.picard_btn.clicked.connect(self.open_in_picard)

        self.cancel_btn = QPushButton("Cancel")
        self.cancel_btn.setObjectName("dangerButton")
        self.cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.cancel_btn.setEnabled(False)
        self.cancel_btn.clicked.connect(self.cancel_download)

        self.download_btn = QPushButton("Download")
        self.download_btn.setObjectName("accentButton")
        self.download_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.download_btn.clicked.connect(self.start_download_thread)

        actions_layout.addWidget(self.picard_btn)
        actions_layout.addStretch()
        actions_layout.addWidget(self.cancel_btn)
        actions_layout.addWidget(self.download_btn)
        
        main_layout.addLayout(actions_layout)
        self.update_download_button_state()

    def apply_mocha_theme(self):
        # Standard Catppuccin Mocha Palette
        self.setStyleSheet(
            """
            QMainWindow, QWidget {
                background-color: #1e1e2e; /* Base */
                color: #cdd6f4;            /* Text */
                font-family: 'Segoe UI', system-ui, sans-serif;
                font-size: 10pt;
            }
            
            /* Typography */
            QLabel#titleLabel {
                color: #cba6f7; /* Mauve */
                font-size: 24pt;
                font-weight: 700;
                letter-spacing: -0.5px;
            }
            QLabel#subTitleLabel {
                color: #a6adc8; /* Subtext0 */
                font-size: 11pt;
                font-weight: 400;
            }
            QLabel#sectionLabel {
                color: #bac2de; /* Subtext1 */
                font-weight: 500;
                font-size: 10pt;
            }
            QLabel#statusLabel {
                color: #a6e3a1; /* Green */
                font-family: 'Consolas', monospace;
                font-size: 9pt;
            }
            QLabel#warningLabel {
                color: #f38ba8; /* Red */
                background-color: rgba(243, 139, 168, 0.1);
                padding: 12px;
                border-radius: 8px;
                border: 1px solid rgba(243, 139, 168, 0.2);
            }

            /* Containers & Inputs */
            QFrame#cardContainer {
                background-color: #181825; /* Mantle */
                border-radius: 12px;
                border: 1px solid #313244; /* Surface0 */
            }
            
            QLineEdit#urlEditor {
                background-color: #313244; /* Surface0 */
                color: #cdd6f4;
                border: 1px solid #45475a; /* Surface1 */
                border-radius: 12px;
                padding: 16px 20px;
                font-size: 12pt;
                font-weight: 500;
            }
            QLineEdit#urlEditor:focus {
                border: 1px solid #cba6f7; /* Mauve */
                background-color: #45475a; /* Surface1 */
            }
            
            QLineEdit#folderEntry {
                background-color: #313244; /* Surface0 */
                color: #cdd6f4;
                border: 1px solid #45475a; /* Surface1 */
                border-radius: 6px;
                padding: 8px 12px;
            }
            
            QComboBox#formatCombo {
                background-color: #313244; /* Surface0 */
                color: #cdd6f4;
                border: 1px solid #45475a; /* Surface1 */
                border-radius: 6px;
                padding: 6px 12px;
                min-width: 80px;
            }
            QComboBox#formatCombo:hover {
                border: 1px solid #585b70; /* Surface2 */
            }
            QComboBox::drop-down { border: none; }
            QComboBox QAbstractItemView {
                background-color: #313244;
                color: #cdd6f4;
                border: 1px solid #45475a;
                selection-background-color: #45475a;
            }

            /* Progress Bar */
            QProgressBar#progressBar {
                background-color: #313244; /* Surface0 */
                border: none;
                border-radius: 4px;
                min-height: 8px;
                max-height: 8px;
            }
            QProgressBar#progressBar::chunk {
                background-color: #cba6f7; /* Mauve */
                border-radius: 4px;
            }

            /* Buttons */
            QPushButton {
                border-radius: 8px;
                padding: 10px 20px;
                font-weight: 600;
                font-size: 10pt;
                outline: none;
            }
            
            /* Primary Action */
            QPushButton#accentButton {
                background-color: #cba6f7; /* Mauve */
                color: #11111b;            /* Crust for high contrast text on accent */
                border: none;
            }
            QPushButton#accentButton:hover {
                background-color: #b4befe; /* Lavender */
            }
            QPushButton#accentButton:disabled {
                background-color: #45475a; /* Surface1 */
                color: #7f849c;            /* Overlay1 */
            }
            
            /* Secondary Action */
            QPushButton#secondaryButton {
                background-color: #45475a; /* Surface1 */
                color: #cdd6f4;
                border: none;
            }
            QPushButton#secondaryButton:hover {
                background-color: #585b70; /* Surface2 */
            }
            
            /* Ghost/Tertiary Action */
            QPushButton#ghostButton {
                background-color: transparent;
                color: #bac2de;            /* Subtext1 */
                border: 1px solid #45475a; /* Surface1 */
            }
            QPushButton#ghostButton:hover {
                color: #cdd6f4;
                border: 1px solid #585b70; /* Surface2 */
                background-color: #313244; /* Surface0 */
            }
            
            /* Danger Action */
            QPushButton#dangerButton {
                background-color: transparent;
                color: #f38ba8; /* Red */
                border: 1px solid rgba(243, 139, 168, 0.4);
            }
            QPushButton#dangerButton:hover {
                background-color: rgba(243, 139, 168, 0.15);
                border: 1px solid #f38ba8;
            }
            QPushButton#dangerButton:disabled {
                border: 1px solid transparent;
                color: #585b70; /* Surface2 */
            }
            """
        )

    def select_directory(self):
        folder = QFileDialog.getExistingDirectory(self, "Select Download Folder", self.folder_entry.text())
        if folder:
            self.folder_entry.setText(folder)

    def cancel_download(self):
        if self.is_downloading:
            self.cancel_event.set()
            self.status_label.setText("Interrupting process. Please wait...")
            self.cancel_btn.setEnabled(False)

    def open_in_picard(self):
        download_folder = self.folder_entry.text()
        
        if not os.path.exists(download_folder):
            QMessageBox.warning(self, "Folder Error", "The selected directory does not exist yet.")
            return

        try:
            subprocess.Popen(["picard", download_folder])
            self.status_label.setText("MusicBrainz Picard launched successfully.")
        except FileNotFoundError:
            QMessageBox.warning(
                self, 
                "Picard Not Found", 
                "MusicBrainz Picard is missing.\nInstall it using: sudo dnf install picard"
            )
        except Exception as e:
            QMessageBox.critical(self, "Launch Error", f"Failed to launch Picard: {e}")

    def start_download_thread(self):
        if self.is_downloading:
            return

        url = self.url_entry.text().strip()
        if not url:
            self.status_label.setText("Error: No URL provided.")
            return

        # Prepare for single URL processing
        urls = [url]

        self.is_downloading = True
        self.cancel_event.clear()
        self.download_btn.setEnabled(False)
        self.cancel_btn.setEnabled(True)
        self.url_entry.setReadOnly(True)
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
        
        if cancelled:
            self.status_label.setText("Download cancelled.")
            return

        if errors:
            self.status_label.setText("Finished with errors.")
            msg_body = "The following errors occurred:\n" + "\n".join(errors[:3])
            if len(errors) > 3:
                msg_body += f"\n... and {len(errors) - 3} more."
            QMessageBox.warning(self, "Completed with Errors", msg_body)
        else:
            self.status_label.setText("Download completed successfully.")

    def finish_ui_state(self):
        self.is_downloading = False
        self.update_download_button_state()
        self.cancel_btn.setEnabled(False)
        self.url_entry.setReadOnly(False)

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
    app.setStyle("Fusion") # Required on some OS to ensure clean flat rendering
    window = YouTubeDownloaderApp()
    window.show()
    sys.exit(app.exec())