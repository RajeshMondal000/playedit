# PlayEdit

PlayEdit is a Windows desktop app that brings together a **video player, music player, image editor and video editor**. It is built with Python and PySide6, uses libmpv for playback and FFmpeg for media processing, and is designed to work with files stored on your computer.

## Screenshots

<table>
  <tr>
    <td colspan="2" align="center">
      <img src="docs/screenshots/home.png" alt="PlayEdit home screen" width="920"><br>
      <sub><strong>Home</strong> — choose a tool and return to recent work.</sub>
    </td>
  </tr>
  <tr>
    <td align="center" width="50%">
      <img src="docs/screenshots/video-player.png" alt="PlayEdit video player" width="460"><br>
      <sub><strong>Video Player</strong> — play local media and streams with playback and subtitle controls.</sub>
    </td>
    <td align="center" width="50%">
      <img src="docs/screenshots/video-editor.png" alt="PlayEdit video editor" width="460"><br>
      <sub><strong>Video Editor</strong> — arrange clips and tracks, edit, preview and export.</sub>
    </td>
  </tr>
  <tr>
    <td align="center" width="50%">
      <img src="docs/screenshots/music-player.png" alt="PlayEdit music player" width="460"><br>
      <sub><strong>Music Player</strong> — organise a local music library, playlists and playback.</sub>
    </td>
    <td align="center" width="50%">
      <img src="docs/screenshots/image-editor.png" alt="PlayEdit image editor" width="460"><br>
      <sub><strong>Image Editor</strong> — adjust images, work with layers and export.</sub>
    </td>
  </tr>
</table>

> Add the five application screenshots to `docs/screenshots/` using the filenames shown above. The image references are already in place; they will display on GitHub once those files are added.

## Features

### Video Player

- Play local video and audio files, playlists, folders and supported network streams.
- Control playback speed, seek, chapters, frame stepping, repeat and A–B loops.
- Select audio and subtitle tracks, load external tracks and adjust subtitle appearance and timing.
- Use the equalizer, audio output controls and video picture adjustments.
- Keep watch history, resume positions, favourites and bookmarks.
- Use the mini-player, keyboard shortcuts and system media keys.

### Music Player

- Build a music library from folders or individual audio files.
- Browse songs, albums, artists, favourites, recent tracks and playlists.
- Search and edit track metadata; use embedded or folder artwork.
- Manage the playback queue, shuffle, repeat and M3U/M3U8 playlists.
- Use lyrics, the audio visualiser, sleep timer, equalizer and gapless or crossfade transitions.

### Image Editor

- Open multiple pictures and edit them non-destructively.
- Adjust exposure, brightness, contrast, shadows, highlights, white balance, colour and curves.
- Crop, straighten, rotate, flip, resize and correct perspective.
- Apply filters, sharpen, reduce noise, add a vignette and remove backgrounds.
- Add and arrange text, image, shape and paint layers; undo and redo edits.
- Save editable `.peimg` projects and export individual pictures or batches to common image formats.

### Video Editor

- Trim and split clips with timeline markers; choose sections to keep or cut.
- Arrange multiple video and audio tracks, merge clips and edit overlays.
- Adjust clip speed, audio, fades and keyframes.
- Add effects, transitions, subtitles, text, images, picture-in-picture and chroma key.
- Work with proxy copies and preview the edited result.
- Export single videos, merged projects or batches with codec, resolution, frame-rate and compression options. Supported output options depend on the selected container and installed FFmpeg encoders.

## How to use PlayEdit

### Open media

1. Start PlayEdit and choose a tool from the Home screen.
2. Use **Open**, **Add Files** or **Add Folder** in that tool, or drag files into the application.
3. Use the **Settings** button in the shared header to change application and tool preferences.

### Play video

1. Open **Video Player** and choose **Media → Open files** (or press `Ctrl+O`).
2. Use the controls below the video to play, pause, seek, change speed and volume.
3. Use the **Audio** and **Subtitle** menus to choose tracks or load external files. Playback options are also available from the **Playback** menu.

### Build a music library

1. Open **Music Player**.
2. Choose **Add Folder** to scan a music folder, or **Add Files** to import selected tracks.
3. Browse the library tabs or search for a song, album or artist.
4. Double-click a track to play it. Use the queue to play next, reorder or remove tracks.
5. Open **Settings → Music Library** to manage library folders and music playback options.

### Edit an image

1. Open **Image Editor** and add one or more pictures.
2. Select a tool or a section in the right-hand panel, then make adjustments on the canvas.
3. Use **Undo** and **Redo** to step through changes.
4. Save a `.peimg` project to continue editing later, or choose **Export** to create the finished image. Batch export is available when multiple pictures are open.

### Edit a video

1. Open **Video Editor** and choose **Add Video**.
2. Move the playhead along the timeline and add markers to define the sections you want to keep or cut. Choose the corresponding **Keep Selected** or **Cut Selected** mode.
3. Add more clips or tracks, then configure video, effects, audio, subtitles and export settings in the right-hand panel.
4. Save your work from **Projects**. Select **Process Video** to export; use **Export** to configure the output and manage queued jobs.

## Run from source

**Requirements:** 64-bit Windows 10/11, Python 3.13, FFmpeg and a Windows libmpv build.

1. Install FFmpeg and make `ffmpeg` and `ffprobe` available on `PATH`, or set `FFMPEG_DIR` to the FFmpeg `bin` folder.
2. Place `libmpv-2.dll` and its required DLLs in `C:\tools\libmpv`, or set `MPV_HOME` to the folder containing them.
3. From the repository folder, run:

```bat
py -3.13 -m venv .venv-desktop
.venv-desktop\Scripts\python -m pip install -r desktop_requirements.txt
run_desktop.cmd
```

The first background-removal operation may ask to download its model. The model is stored locally and reused on later runs.

## Build

Run `build_exe.cmd` on Windows to create the portable application folder in `dist\PlayEdit\`.

## License

PlayEdit is released under the [MIT License](LICENSE).
