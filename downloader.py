import os
import re
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from itertools import islice
from typing import List

import yt_dlp
from PyQt6.QtCore import QObject, pyqtSignal, pyqtSlot


def clean_music_filenames(filename):
    filename = filename.replace('｜', ' - ').replace('|', ' - ')
    filename = filename.replace('：', ' - ').replace(':', ' - ')

    bracket_fluff = r'(?i)[\[\(]\s*(?:offi?cial|audio|video|visualizer|lyrics?|m[_\/⧸]v|sub|youtube\s*edit\s*ver\.?)\s*[\]\)]'
    cleaned = re.sub(bracket_fluff, '', filename)

    phrase_fluff = r'(?i)\b(?:offi?cial(?:\s+(?:hd|4k|8k))?(?:\s*music)?(?:\s*(?:video|audio|visualizer))?|lyric(?:al)?(?:\s*video)?|video\s*lyrics?|music\s*video|music\s*clip|full\s+(?:song|video|audio)(?:\s+song)?|video\s+song|lyrics?|m[_\/⧸]v|youtube\s*edit\s*ver\.?)\b'
    cleaned = re.sub(phrase_fluff, '', cleaned)

    cleaned = re.sub(r'[\[\(\{]\s*[\]\)\}]', '', cleaned)
    cleaned = re.sub(r'\s{2,}', ' ', cleaned)
    cleaned = re.sub(r'(?:[-_｜|：:]\s*)+(?=\.)', '', cleaned)
    cleaned = re.sub(r'^[\s\-_｜|：:]+', '', cleaned)
    cleaned = re.sub(r'\s+\.', '.', cleaned)

    cleaned = re.sub(r'\s*-\s*-\s*', ' - ', cleaned)
    cleaned = re.sub(r'\s*-\s*(?=\.)', '', cleaned)

    return cleaned.strip()


def clean_downloaded_files(folder_path, downloaded_files):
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


def remove_empty_files(folder_path, candidate_files):
    """Remove zero-byte files from the current batch to avoid empty placeholders."""
    if not os.path.exists(folder_path) or not candidate_files:
        return []

    removed = []
    seen = set()
    for filename in candidate_files:
        if filename in seen:
            continue
        seen.add(filename)

        filepath = os.path.join(folder_path, filename)
        if not os.path.isfile(filepath):
            continue

        try:
            if os.path.getsize(filepath) == 0:
                os.remove(filepath)
                removed.append(filename)
        except OSError:
            continue

    return removed


def remove_partial_download_artifacts(folder_path):
    """Remove yt-dlp temporary files left behind by interrupted downloads."""
    if not os.path.isdir(folder_path):
        return []

    removed = []
    for filename in os.listdir(folder_path):
        filepath = os.path.join(folder_path, filename)
        if not os.path.isfile(filepath):
            continue

        is_temp = (
            filename.endswith(".part")
            or filename.endswith(".ytdl")
            or ".part-Frag" in filename
        )
        if not is_temp:
            continue

        try:
            os.remove(filepath)
            removed.append(filename)
        except OSError:
            continue

    return removed


def write_playlist_m3u(folder_path, playlist_name, playlist_files):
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

    MAX_WORKERS = 5
    CONCURRENT_FRAGMENTS = 8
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
            indexed_urls = list(enumerate(self.urls, 1))
            indexed_iter = iter(indexed_urls)

            with ThreadPoolExecutor(max_workers=self.MAX_WORKERS) as executor:
                future_to_index = {}

                for index, url in islice(indexed_iter, self.MAX_WORKERS):
                    future_to_index[executor.submit(self.download_single, url)] = (index, url)

                while future_to_index:
                    if self.cancel_event.is_set():
                        for pending in future_to_index:
                            pending.cancel()
                        executor.shutdown(wait=False, cancel_futures=True)
                        self.status_changed.emit("Batch cancelled by user.")
                        break

                    done_future = next(as_completed(future_to_index))
                    index, url = future_to_index.pop(done_future)

                    try:
                        downloaded_files, playlist_name = done_future.result()
                        if downloaded_files:
                            batch_downloaded_files.extend(downloaded_files)
                            if playlist_name:
                                playlist_to_files.setdefault(playlist_name, []).extend(downloaded_files)
                        success_count += 1
                    except Exception as exc:
                        print(f"Error on {url}: {exc}")
                        errors.append(f"Item {index}: {str(exc)[:100]}")

                    if not self.cancel_event.is_set():
                        next_item = next(indexed_iter, None)
                        if next_item is not None:
                            next_index, next_url = next_item
                            future_to_index[executor.submit(self.download_single, next_url)] = (next_index, next_url)

            self.status_changed.emit("Cleaning up filenames...")
            removed_empty = remove_empty_files(self.folder, batch_downloaded_files)
            if removed_empty:
                self.status_changed.emit(f"Removed {len(removed_empty)} empty file(s).")
                removed_set = set(removed_empty)
                batch_downloaded_files = [name for name in batch_downloaded_files if name not in removed_set]

            if self.cancel_event.is_set():
                removed_partial = remove_partial_download_artifacts(self.folder)
                if removed_partial:
                    self.status_changed.emit(f"Removed {len(removed_partial)} partial file(s).")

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
            "ignoreerrors": True,
            "quiet": True,
            "no_warnings": True,
            "concurrent_fragment_downloads": self.CONCURRENT_FRAGMENTS,
        }

        if self.output_format == "mp3" or is_music_url:
            options["format"] = "bestaudio[ext=m4a]/bestaudio[ext=webm]/bestaudio/best"
        else:
            options["format"] = "bestvideo[ext=mp4]+bestaudio[ext=m4a]/bestvideo+bestaudio[ext=webm]/best[ext=mp4]/best"

        with yt_dlp.YoutubeDL(options) as ydl:
            info = ydl.extract_info(url, download=True)
            downloaded_files = self._collect_downloaded_filenames(info, ydl)
            playlist_name = self._extract_playlist_name(info)
            return downloaded_files, playlist_name
