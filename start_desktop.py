"""Entry point for the PlayEdit desktop shell."""
from __future__ import annotations

import logging
import subprocess
import sys
import tempfile
import time
import traceback

STARTED = time.perf_counter()  # before the heavy imports, for the startup log
from logging.handlers import RotatingFileHandler
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QGuiApplication, QIcon
from PySide6.QtWidgets import QApplication, QMessageBox

from desktop_app import __version__
from desktop_app.main_window import MainWindow
from desktop_app.playlist.service import AUDIO_EXT, VIDEO_EXT
from desktop_app.runtime import bundle_root, data_dir, find_tool, migrate_old_data
from desktop_app.styles import APP_STYLESHEET


def setup_logging() -> None:
    """A windowed EXE has no console, so errors go to a log file."""
    try:
        data_dir().mkdir(parents=True, exist_ok=True)
        log = RotatingFileHandler(data_dir() / "app.log", maxBytes=1_000_000,
                                  backupCount=3, encoding="utf-8")
        logging.basicConfig(handlers=[log], level=logging.INFO, force=True,
                            format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    except OSError:
        pass

    def report(kind, value, trace) -> None:
        logging.error("Unhandled error", exc_info=(kind, value, trace))
        if QApplication.instance():
            QMessageBox.warning(None, "Unexpected error", f"{kind.__name__}: {value}")

    sys.excepthook = report


def play_test_clip(mpv, ffmpeg) -> None:
    """Decode a real file with the bundled libmpv."""
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        clip = str(Path(folder) / "test.mp4")
        subprocess.run([ffmpeg, "-v", "error", "-f", "lavfi", "-i", "testsrc=d=5",
                        "-c:v", "mpeg4", clip], check=True, capture_output=True,
                       stdin=subprocess.DEVNULL, timeout=60)
        player = mpv.MPV(vo="null", ao="null")
        try:
            player.play(clip)
            deadline = time.monotonic() + 20
            while (player.time_pos or 0) < 0.5:
                if time.monotonic() > deadline:
                    raise RuntimeError("libmpv did not play the test clip")
                time.sleep(0.1)
        finally:
            player.terminate()


def check_storage_and_projects() -> None:
    """The data folder is writable, a project round-trips and ONNX Runtime loads."""
    import tempfile

    from desktop_app.runtime import data_dir
    from desktop_app.services import background, image_ops

    data_dir().mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=data_dir()) as folder:
        project = Path(folder) / "test.peimg"
        image_ops.save_project(project, Path(folder) / "a.png", image_ops.State())
        image_ops.load_project(project)
    if background.installed():
        import onnxruntime  # noqa: F401


def self_test() -> int:
    """Used by build.py: are the bundled FFmpeg and libmpv usable?"""
    try:
        for name in ("ffmpeg", "ffprobe"):
            tool = find_tool(name)
            if not tool or bundle_root() not in Path(tool).parents:
                raise RuntimeError(f"{name} is not bundled")
            subprocess.run([tool, "-version"], check=True, capture_output=True,
                           stdin=subprocess.DEVNULL)
        from desktop_app.player.mpv_runtime import load_mpv_module
        play_test_clip(load_mpv_module(), find_tool("ffmpeg"))
        check_storage_and_projects()
    except Exception:
        logging.exception("Self-test failed")
        return 1
    return 0


def main() -> int:
    if "--self-test" in sys.argv:
        setup_logging()
        return self_test()
    migrate_old_data()  # before anything creates the new folders
    setup_logging()
    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv)
    app.setApplicationName("PlayEdit")
    app.setApplicationVersion(__version__)
    app.setOrganizationName("PlayEdit")
    app.setWindowIcon(QIcon(str(bundle_root() / "assets" / "icon.ico")))
    app.setStyle("Fusion")
    # No app-wide sheet here: the window styles itself, and dropping an app sheet once
    # every widget existed cost over a second at each start.

    try:
        files = app.arguments()[1:]
        # Opened with a video or song: build only the player. The rest follows later.
        media = bool(files) and all(Path(f).suffix.lower() in VIDEO_EXT | AUDIO_EXT for f in files)

        def took(step: str) -> None:
            logging.info("Startup: %s after %.2f s", step, time.perf_counter() - STARTED)

        window = MainWindow(start_home=not media)
        window.player_page.media_opened.connect(
            lambda _: took("media loaded"), Qt.ConnectionType.SingleShotConnection)
        window.show()
        window.start_session()
        took("window shown")
        # Opened once the event loop runs, so the window is drawn first.
        QTimer.singleShot(30, lambda: window.open_paths(files))
        if media:  # also if the file never loads
            window.preload("home", "editor", delay=8000)
    except Exception as exc:
        logging.exception("Startup failed")
        details = "".join(traceback.format_exception_only(type(exc), exc)).strip()
        app.setStyleSheet(APP_STYLESHEET)
        QMessageBox.critical(None, "Application startup failed", details)
        return 1
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
