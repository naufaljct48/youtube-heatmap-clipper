# YouTube Heatmap Clipper

[Bahasa Indonesia](README.md) · **English**

Find the most replayed moments in a YouTube video, adjust the cuts, and export up to **30 clips** in one batch. For a video on your computer, select ranges directly on the timeline. Processing runs locally without an API key.

[Get started](#get-started-on-windows) · [Choose clips](#choose-clips) · [Captions](#captions) · [Exports](#exports) · [CLI](#cli) · [Troubleshooting](#troubleshooting)

![Studio showing the timeline, two selected clips and portrait export settings](images/studio-en.png)

## Get started on Windows

Install **Python 3.11** and Git. For YouTube, install **Node.js or Deno** as well. Run the following commands in PowerShell.

```powershell
git clone https://github.com/naufaljct48/youtube-heatmap-clipper.git
cd youtube-heatmap-clipper
.\update-ffmpeg.ps1
.\start.bat
```

- **Already have FFmpeg?** Skip `update-ffmpeg.ps1` if `ffmpeg` and `ffprobe` are on your PATH. Use a build with libx264, AAC and libass. The Windows x64 script verifies the SHA-256 checksum before installing version 9.1 in `.cache/ffmpeg/`. The app prefers this local installation.
- **On subsequent runs**, double-click `start.bat`. The launcher creates or reuses `venv`, installs core dependencies and attempts to install Faster-Whisper. Initial setup needs internet access.
- Open [Studio](http://127.0.0.1:5000/) and switch **ID** to **EN**. Leave the terminal open while the app runs.

**Try it without a URL.** The *Alpine Sunset* demo uses a silent video and simulated heatmap. Click **Export 1 clip**, then play the result in **Exports**. To recreate the two clips shown above, click **Add clip** before exporting and rename each clip with the pencil icon.

<details>
<summary>Manual setup, macOS, Linux and launcher options</summary>

Run these commands from the project directory. On macOS or Linux, create the environment with `python3` and replace `.\venv\Scripts\python.exe` with `./venv/bin/python`. Install FFmpeg and ffprobe with your system package manager.

```powershell
python -m venv venv
.\venv\Scripts\python.exe -m pip install -U -r requirements.txt
# Optional, only for Whisper transcription
.\venv\Scripts\python.exe -m pip install -U -r requirements-subtitles.txt
.\venv\Scripts\python.exe run.py --check
.\venv\Scripts\python.exe webapp.py
```

Set these variables in PowerShell before running `start.bat`. They apply to the current terminal session.

| Variable | Effect |
| --- | --- |
| `$env:YHC_SKIP_WHISPER='1'` | Skip installing Whisper. YouTube captions and SRT import still work. |
| `$env:YHC_UPDATE='1'` | Upgrade the packages in `venv`, including yt-dlp. |
| `$env:YHC_CHECK_ONLY='1'` | Run setup and checks without starting the server. |

</details>

## Choose clips

1. **Load a video.** Paste a YouTube URL and click **Analyze video**, or choose **Local video**. Use a browser-compatible file, preferably an H.264/AAC MP4 under 2 GiB. At export, the browser sends a copy to the local server. The app removes the temporary copy after processing.
2. **Read the clip list.** Titles come from chapters or lines of dialogue. Studio fetches available YouTube captions after analysis, even when export captions are off. Click the pencil to rename a clip. Clear the field to restore the suggestion.
3. **Adjust the cut.** Drag the green selection or either handle. Arrow keys move the focused handle by 0.1 seconds, or one second with Shift. Time fields accept decimal seconds, `MM:SS` and `HH:MM:SS`. Each clip must last at least one second.
4. **Select the outputs.** Check the clips you want. Choose 9:16, 4:5, 1:1, 16:9 or **Original**. For fixed ratios, set the short edge to 720 or 1080 pixels. Enable **Normalize audio** to target −16 LUFS.

### What the replay score means

**100/100** marks the highest *Most Replayed* peak in this video. A score of 89 describes replay intensity relative to that peak. It does not measure audience share or predict virality.

Studio selects peaks scoring at least 40/100, starting with the strongest. Suggestions do not overlap and last up to 60 seconds each. If none qualify, Studio uses the start of each chapter or opens a manual range. Click **Analyze video** again after changing **Heatmap settings**. The app exports edited ranges without adding more padding.

### Follow speaker

For 9:16, 4:5 and 1:1, Studio selects **Follow speaker · YuNet** by default when you load a YouTube or local video. Tracking runs **during export**. The YouTube player previews the source with whole-second boundaries. Static framing previews are available for local files and the demo.

OpenCV YuNet uses face positions and mouth movement to estimate who is speaking. The crop moves with the subject and switches at camera cuts. Wide groups stay in frame over a blurred background. If no faces are detected, the app uses a center crop. When several people speak at once, check the result in Exports or choose a fixed layout.

## Captions

Enable **Auto captions** and select the spoken language. Auto mode tries matching creator captions, then the original YouTube speech recognition track. If neither is available, the app tries local Whisper.

| Source | How to use it |
| --- | --- |
| YouTube | Choose **Review transcript** to read and correct the lines before export. |
| Import SRT | Use UTF-8, up to 2 MB, with non-overlapping timestamps on the **source video** timeline. |
| Whisper | Transcription runs on the CPU during export. The default `small` model downloads on first use. Enter names and terms to guide recognition. |

The transcript editor shows times relative to **each clip**. Clear a row to remove its text, then choose **Apply changes**. Edits last for the current session and apply to the same source, language and time range.

Choose **Highlight**, **White** or **Dark box**. If word timestamps are unavailable or an edit changes the word count, captions display by phrase. For a custom font, place TTF/OTF files in a subfolder such as `fonts/Brand` and enter the font name and folder.

## Exports

[Export history](http://127.0.0.1:5000/#exports) shows the 30 most recent web jobs. Click a thumbnail to play the finished MP4 inline or choose **Expand**. You can watch a completed clip while the next one renders.

![Two exported clips with playable previews, source ranges and download buttons](images/exports-en.png)

Files stay in `clips/<id>/` until you remove them.

| File | Contents |
| --- | --- |
| `clip_1.mp4` | H.264 video, AAC audio when present and burned-in captions if enabled. |
| `clip_1.srt` | Plain text and clip-relative timings. Editing the SRT leaves the rendered MP4 unchanged. |
| `job.json` | Clip titles, status, caption sources and tracking statistics when available. Web exports only. |

## CLI

Export eight seconds of the demo, then try three YouTube suggestions. Replace the URL with the video you want to process.

```powershell
.\venv\Scripts\python.exe run.py --file static/sample.mp4 --start 00:08 --end 00:16 --ratio 4:5 --crop fit --subtitle n
.\venv\Scripts\python.exe run.py --url "https://youtu.be/YE7VzlLtp-4" --max-clips 3 --ratio 9:16 --crop speaker --subtitle y --language en
```

For local input, supply `--start` and `--end`. CLI runs create their own folders under `clips/` and do not appear in web history.

| Goal | Options |
| --- | --- |
| Import captions | `--srt source.srt` |
| Transcribe locally | `--subtitle y --subtitle-source whisper --whisper-model large-v3-turbo --vocabulary "Names, terms"` |
| Style captions | `--subtitle-style highlight --subtitle-size medium --subtitle-location bottom` |
| See all options | `.\venv\Scripts\python.exe run.py --help` |
| Run the local tests with FFmpeg | `.\venv\Scripts\python.exe -m unittest -v` |

## Troubleshooting

| Symptom | What to try |
| --- | --- |
| FFmpeg or ffprobe missing | Stop the app, install both tools, then run `run.py --check` with the Python executable in `venv`. |
| Section downloads stall | Choose **Full source once** if you have enough disk space. Choose **Selected sections only** to save bandwidth. |
| YouTube fails to load | Update yt-dlp and check Node.js or Deno. If embedding is restricted, use the YouTube link below the player. For videos requiring sign-in, use a local copy you have permission to process. |
| No speech detected | Check the audio and language, import an SRT or export without captions. |

Auto download mode tries one shared download when reported stream sizes fit within a combined 512 MiB. For videos longer than 15 minutes, it looks for at least 720p. If no suitable format is available, it requests individual sections through FFmpeg.

## Credits and license

This project started from [yt-heatmap-clipper](https://github.com/0xACAB666/yt-heatmap-clipper) and uses the [MIT license](LICENSE).

- The tracking code in `autoframe/` adapts [AutoClip](https://github.com/zhouxiaoka/autoclip/tree/880128148ead635125f2a77a1ee71a899b8bd1d0/backend/services/studio/framing_parts). See the [AutoClip license](autoframe/LICENSE-AutoClip.txt) and [YuNet model license](autoframe/face_detection_yunet-LICENSE.txt).
- [OpenMotion](https://github.com/nexu-io/openmotion) and [ffmpeg-skill](https://github.com/kajisho5/ffmpeg-skill) informed transcript editing, captions and media processing.
- The app serves [Tabler icons](static/tabler-LICENSE.txt) and [fonts](fonts/) locally.
