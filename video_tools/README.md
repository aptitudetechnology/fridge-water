# Making the video

`make_video.py` turns `fridge-water.html` into a vertical (1080 x 1920) MP4 for phones: every picture in page order,
with the Heart narration, the page's own sound effects, large captions, the five-link argument strip, act title
cards and an end card with the labels and credits. It also writes subtitles (`.srt`) and a chapter list.

The video files themselves are not kept in the repository (`*.mp4` is git-ignored).

## Needs

- Python 3.11 with `av` (PyAV, which carries the H.264 and AAC encoders), `numpy` and `soundfile`
- `chromium-browser` (draws the frames from the real page and renders the sound effects)
- `node` (reads the narration out of the page)
- A network connection, so the page's web fonts load

## Run

```
python video_tools/make_video.py out.mp4 /path/to/workdir               # the whole tour (about 26 minutes of video; about 15 minutes to make)
python video_tools/make_video.py out.mp4 /path/to/workdir night spout   # only some pictures
python video_tools/make_video.py out.mp4 /path/to/workdir $(cat video_tools/short-cut.txt)   # the short version (under 15 minutes)
STILLS=1 python video_tools/make_video.py out.mp4 /path/to/workdir      # one frame per line, in workdir/frames, to check layout
```

The script serves the repository on `127.0.0.1` while it runs. If a headless browser is left running afterwards
(the snap version of Chromium may not let the script close it), `pkill -f _harness.html` closes it.

## How it stays in step with the page

Frames are drawn by the page's own scene functions, timed by the same rules the page uses during narration, so a
change to a picture or a narration line carries into the next video. Check with `STILLS=1` after changing a picture:
nothing checks layout automatically. Nothing checks the sound either; listen before publishing.

## Credits that must travel with the video

The end card carries them. The groan recording is by Mike Koenig (soundbible.com/831-Groan.html), CC BY 3.0, so keep
the credit if you trim the video. See `sfx/README.md`.
