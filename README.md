# PlayEdit

A Windows desktop app with four tools: Video Player, Music Player, Image Editor and Video Editor. Watch with libmpv, then trim, cut, merge and compress with FFmpeg. Your files stay on your computer.

## Features

The home screen opens each tool. Dropped pictures open in the Image Editor; video, audio and `.playedit` files open as before. The Music Player and Image Editor are early shells: audio plays in the Video Player, and pictures can only be viewed.

**Player**
- Video and audio playback with playlists (M3U/M3U8)
- Playback speed from 0.25× to 4×, A-B loop and frame stepping
- Subtitles with delay and appearance controls, and audio track selection
- 10-band equalizer, picture adjustments, crop, rotate and zoom
- Screenshots, resume playback, history, favorites and bookmarks
- Customisable keyboard shortcuts

**Editor**
- Timeline with markers to keep or cut sections, with undo and redo
- Merge several videos, or batch export them
- Export to MP4, MOV, MKV or WebM
- H.264, H.265, VP8, VP9, AV1, ProRes and DNxHR video (not every codec fits every format)
- Compress by quality, target file size or CRF, or copy without re-encoding
- Ten project save slots

## Requirements (to build from source)

- Windows 10 or 11, 64-bit
- [Python 3.13](https://www.python.org/downloads/)
- [FFmpeg](https://ffmpeg.org/download.html), with `ffmpeg` on PATH or `FFMPEG_DIR` set to its `bin` folder
- `libmpv-2.dll` from an [mpv Windows build](https://mpv.io/installation/), placed in `C:\tools\libmpv` or in the folder set by `MPV_HOME`
- [Inno Setup](https://jrsoftware.org/isdl.php), only for the installer

## Run from source

```bat
py -3.13 -m venv .venv-desktop
.venv-desktop\Scripts\python -m pip install -r desktop_requirements.txt
run_desktop.cmd
```

## Build

| Step | Command | Output |
|---|---|---|
| 1. App | `build_exe.cmd` | `dist\PlayEdit\` (portable folder) |
| 2. Installer | `build_installer.cmd` | `dist\installer\PlayEdit-Setup.exe` |

The installer needs no admin rights and adds the app to Explorer's "Open with" menu.

## Editor shortcuts

| Key | Action |
|---|---|
| Space | Play or pause |
| A or M / Delete | Add or remove a marker |
| Double right-click | Select a section |
| Left / Right | Move 1 s (10 s with Shift) |
| , / . | Previous or next frame |
| Ctrl+Z / Ctrl+Y | Undo or redo |
| S / Ctrl+S | Save frame or project |


## Project structure

```
desktop_app/
  pages/      Home, player and editor screens
  player/     libmpv integration
  services/   FFmpeg export, audio, video and subtitles
  library/    History, favorites and bookmarks
  playlist/   Playlist logic
  widgets/    Dialogs, timeline and overlays
tests/        Automated tests
```

## Data and logs

- Editor projects and `app.log`: `%LOCALAPPDATA%\PlayEdit`
- Player settings and library: `%APPDATA%\PlayEdit`

## License

The source code is under the [MIT License](LICENSE).

