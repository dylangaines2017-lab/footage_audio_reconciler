# Footage Audio Reconciler

Pairs each video clip with its separately recorded (dual-system) audio. It matches the camera's
scratch audio against every audio recording, the same way Premiere Pro's
**Synchronize → Audio** works, and then copies the results into tidy folders.

**Your original files are never modified, moved, renamed or deleted.** Files are only read
(by ffmpeg) and copied.

## Output

```
<output folder>/
└── Grouped Footage 2026-11-29 23-41-07/
    ├── C0001/
    │   ├── C0001.MP4
    │   ├── ZOOM0001.WAV          ← every recorder file that matched (e.g. boom + lav)
    │   ├── ZOOM0001_LAV.WAV
    │   └── sync_info.json        ← exact offset of each audio file
    ├── C0002/ …
    ├── _No Match/
    │   ├── Video/                ← clips with no matching audio (or no audio track)
    │   └── Audio/                ← recordings that matched no clip
    ├── Synced Clips - Premiere.xml   ← import into Premiere Pro (see below)
    ├── sync_report.csv
    └── sync_report.json
```

If two clips share a name (e.g. `C0001.MP4` from two cards), the second folder is named `C0001 (2)`.

## Requirements

- Python 3.10+
- [ffmpeg](https://ffmpeg.org) (`brew install ffmpeg` on macOS)

## Running it

**App (easiest):** double-click `Footage Reconciler.command`. The first launch sets everything up.
A page opens in your browser where you:

1. Pick the video and audio folders, then click **Analyze**.
2. Review the matches, their offsets and confidence scores.
3. Pick an output folder, then click **Copy & group files**. Leave "Create Premiere Pro XML"
   ticked to get ready-synced sequences.

**Command line:**

```bash
python3 -m venv .venv && .venv/bin/pip install -e .
.venv/bin/footage-reconciler /path/to/Video /path/to/Audio -o /path/to/Output
.venv/bin/footage-reconciler /path/to/Video /path/to/Audio --dry-run   # preview only
```

| Option | Meaning |
|---|---|
| `-o, --output` | Where to create `Grouped Footage <timestamp>` (default: the folder containing the video folder) |
| `-t, --threshold` | Minimum confidence for a match (default 9). Raise it if you see false matches; lower it for very noisy camera audio |
| `--best-only` | Keep only the single best audio file per clip |
| `--no-recursive` | Don't search sub-folders |
| `--dry-run` | Analyze and print the plan without copying anything |
| `--no-xml` | Don't write the Premiere Pro XML |
| `--mute-camera-audio` | Disable the camera's scratch audio in the Premiere sequences |

## Premiere Pro XML

In Premiere, choose **File → Import** and pick `Synced Clips - Premiere.xml` from the output
folder. You get:

- **A bin called "Synced Clips"** with one sequence per clip. The video is on V1, the camera audio is
  on the first audio tracks, and every matched recording is on the tracks below. Everything is
  already lined up and linked, so it moves together.
- **An "All Synced Clips" sequence** with every synced clip back to back and a 1-second gap
  between them. If clips were shot at different frame rates, you get one of these per frame rate.

The XML points at the copies inside the grouped folders, never at your original card or recorder
files. Each sequence's frame rate and resolution come from its clip. Each recording channel gets its
own track.

Sequences are cut on whole frames, but a sound offset is rarely a whole number of frames. The exact
offset is also written in Premiere's own sub-frame timing fields (`pproTicksIn` and
`pproTicksOut`), so sync stays accurate to the sample instead of being rounded to the nearest
frame.

The file uses the standard Final Cut Pro 7 XML format, so DaVinci Resolve and Final Cut Pro (through
a converter) can also read it.

## How matching works

1. Each file's first audio track is decoded at 8 kHz and turned into a compact "fingerprint": the
   changes in loudness across 8 frequency bands, 100 times a second. Because it tracks changes in
   loudness rather than absolute level, the fingerprint holds up when a camera mic and a lav sound
   different.
2. Every clip is cross-correlated against every recording at every possible offset. This covers
   clips that start before the recorder, as well as one long recorder file covering many clips.
   The **confidence** score tells you how far the best alignment stands out from chance. In
   testing, true matches scored about 30–40 and unrelated audio about 4–5.
3. Each accepted match is refined to sub-millisecond accuracy on the raw waveforms, using GCC-PHAT
   cross-correlation.

A ⚠ next to a confidence score means a second offset scored almost as well, which can happen with
repetitive audio such as music. Check those clips by hand.

## Tests

```bash
.venv/bin/pytest
```

The tests build a synthetic shoot (recorder files, camera clips with degraded audio, a clip with no
audio, an unrelated recording, duplicate clip names, AppleDouble junk files). They check the matches,
check that each offset is within 3 ms, check the folder layout, and check that the source files are
byte-for-byte unchanged afterwards.
