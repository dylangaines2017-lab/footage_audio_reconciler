# Footage Audio Reconciler: technical reference

This is for developers and anyone using the command line. For the step-by-step guide, see
[README.md](README.md).

## Requirements

- Python 3.10+
- [ffmpeg](https://ffmpeg.org) and ffprobe on `PATH` (`brew install ffmpeg` on macOS)
- numpy (installed automatically by `pip install -e .`)
- Reading slates on camera needs a text reader, installed automatically where it can be:
  - macOS: Apple Vision via pyobjc (any supported Python);
  - Windows: Windows.Media.Ocr via pywinrt (Python 3.11+) and RapidOCR via onnxruntime
    (Python ≤ 3.14; onnxruntime has no 3.15 build yet);
  - Linux: `pip install -e ".[rapidocr]"` (Python ≤ 3.14).

## Platforms

- **macOS:** the `Footage Reconciler.command` launcher; the folder picker uses `osascript`.
- **Windows 10/11:** the `Footage Reconciler (Windows).bat` launcher, which must keep CRLF line
  endings (enforced by `.gitattributes`). It finds Python through `py -3` or `python` and adds
  winget's `Links` folder to `PATH`. The folder picker is a PowerShell `FolderBrowserDialog` with
  a top-most owner window and UTF-8 output. "Show in File Explorer" runs `explorer`. The server
  doesn't set `SO_REUSEADDR` on Windows, so a second copy can't silently share the port. Pasted
  paths have Windows' "Copy as path" quotes stripped.
- **Linux:** runs from the command line or `footage-reconciler-ui`; there's no folder picker.
- **Reports:** always UTF-8 (the CSV with a byte-order mark for Excel), whatever the system's
  default encoding is.
- **Premiere XML paths:**
  - drive paths become `file://localhost/D%3A/…`;
  - network shares (`\\server\share\…`) become `file://server/share/…`.
- **Automated tests:** [`.github/workflows/tests.yml`](.github/workflows/tests.yml) runs the
  suite on Windows, macOS and Linux with Python 3.10 and 3.13. It also starts the app through
  the Windows `.bat` launcher and checks that the page is served.

## Command line

```bash
python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'
# Windows: py -3 -m venv .venv  then  .venv\Scripts\pip install -e ".[dev]"
.venv/bin/footage-reconciler /path/to/Video /path/to/Audio -o /path/to/Output
.venv/bin/footage-reconciler /path/to/Video /path/to/Audio --dry-run   # preview only
.venv/bin/footage-reconciler-ui                                         # start the web UI
```

| Option | Meaning |
|---|---|
| `-o, --output` | Where to create `Grouped Footage <timestamp>` (default: the folder containing the video folder) |
| `-t, --threshold` | Minimum confidence for a match (default 9) |
| `--best-only` | Keep only the best-matching recording (take) per clip |
| `--no-recursive` | Don't search sub-folders |
| `--dry-run` | Analyze and print the plan without copying anything |
| `--no-xml` | Don't write the Premiere Pro XML |
| `--mute-camera-audio` | Disable the camera's scratch audio in the Premiere sequences |
| `--no-clock-fallback` | Don't place clips with silent camera audio by the camera clock |
| `--label {clip,scene-take}` | Name clip folders and sequences by clip name (default) or `Sc<scene> Tk<take> - <clip>` |
| `--audio-format {original,mono,stereo}` | How matched recorder audio is written into clip folders (default: original) |
| `-j, --workers` | Number of files processed in parallel |

## Output layout

```
<output folder>/
└── Grouped Footage 2026-11-29 23-41-07/
    ├── C0001/
    │   ├── C0001.MP4
    │   ├── 101026_080014_Tr1.WAV     ← every file of the matched recorder take
    │   ├── 101026_080014_Tr2.WAV
    │   ├── 101026_080014_TrLR.WAV
    │   └── sync_info.json            ← exact offset of each audio file
    ├── C0002/ …
    ├── _No Match/
    │   ├── Video/
    │   └── Audio/
    ├── Synced Clips - Premiere.xml
    ├── sync_report.csv
    └── sync_report.json
```

If two clips share a name (e.g. from two cards), the second folder is named `C0001 (2)`. Files
are copied in chunks to `<name>.partial`, size-checked, then renamed into place. Free space is
checked before copying starts, and the output may not be inside either source folder.

## How matching works

1. **Fingerprints:** each file's first audio stream is decoded to mono at 8 kHz. That is turned
   into 8-band log-energy onset features at 100 frames per second, each normalised to zero mean
   and unit variance. This makes the fingerprint robust to gain and EQ differences between mics.
2. **Coarse search:** every clip is cross-correlated with every recording at every possible
   offset, using an FFT and summing across bands. Scores are normalised by
   √(overlap × bands), then converted to a robust z-score (median/MAD), which is the
   **confidence**. Partial overlaps are allowed, with a minimum of 5 s or 80 % of the shorter
   file.
3. **Acceptance:** a match needs confidence ≥ threshold (default 9) **and distinctness ≥ 2.5**.
   Distinctness is the peak z-score divided by the best z-score more than ±1 s away. On a real
   49-clip shoot, true matches scored 4.5–30× and false ones ≤ 1.6×. Confidence alone allowed
   short clips (12–15 s) to "match" 10–20 unrelated recordings.
4. **Takes:** multi-track recorders write one file per input for each take
   (`*_Tr1`, `*_Tr2`, `*_TrLR`, `*_Mic`, `*_LR`, `*_MS`, `*_ChN`, `*_L`, `*_R`). These files are
   grouped into one take by folder and name prefix. A take is matched once, using its best file,
   and its other files are included at the same offset. Their lengths must be within 1 s of each
   other.
5. **Fine sync:** the take's best file is refined with GCC-PHAT on 16 kHz waveforms (±250 ms
   search, 20 s window, noise floor measured over all lags). The result is accurate to well under
   a millisecond. If the GCC peak is weak, the coarse 10 ms result is kept.
6. **Silence:** files with an average level below −60 dBFS count as silent. A clip with silent
   camera audio is reported as such and not compared. A silent recorder input is copied with its
   take but left off the Premiere timeline.
7. **Dual mono:** a stereo file whose channels are identical (correlation > 0.999, level
   difference < 0.5 dB) takes one timeline track.

## Camera-clock fallback (silent camera audio only)

Only clips whose camera audio is silent go through this fallback. Clips that fail to match for
any other reason stay unmatched. It is in [`clock.py`](footage_reconciler/clock.py) and runs after
sound matching. Disable it with `--no-clock-fallback`.

1. **Recorder clock:** each recording's start comes from its Broadcast WAV `bext` chunk. That is
   `date` plus `time_reference` samples since midnight, which is sample-accurate; if there's no
   time reference, `date` plus the origination time is used. Files without these timestamps can't
   be placed.
2. **Camera clock:** three candidate readings are tried, in order of preference:
   - `creation_time` as the start of recording;
   - time-of-day timecode, which only fits if it is free-run;
   - `creation_time` as the end of recording.

   The first one is used unless another fits more than twice as well. This matters because when
   the calibration clips are all about the same length, the "start" and "end" readings can't be
   told apart.
3. **Fit:** for every sound-matched clip, the difference is (recorder start of its best take +
   sync offset) − camera reading. The tool takes the median of those differences, drops outliers
   more than 10 s away, and checks the result. It needs ≥ 3 clips, ≥ 60 % of them agreeing, and a
   spread ≤ 5 s; otherwise the fallback is skipped and the reason says so.
4. **Placement:** the clip's predicted recorder-clock span is compared with each take's span
   [start, start + duration]. The take with the most overlap wins, and the overlap must be at
   least half of the shorter of the clip and the take. Every file of that take is included.
   Silent inputs are still kept off the timeline.
5. **Marking:** these matches are marked `method: "clock"` with an `uncertainty`, which is the
   largest disagreement among the calibration clips. The UI labels them "clock ±N s", the CSV
   marks them "matched by camera clock", and the Premiere sequence is named
   `… (clock sync - check)`.

On a real 49-clip shoot (Sony A7S III with whole-second creation times, Zoom H5studio):
- the fit spread was ±1.9 s;
- placing each of the 38 sound-matched clips with the clock model, after leaving that clip out
  of the fit, chose the correct take 38/38 times;
- the offset error was 0.5 s at the median, 1.1 s at the 90th percentile, and 1.9 s at worst.

## Scene/take labels

`media.read_scene_take` reads a WAV's `iXML` chunk (`<SCENE>`, `<TAKE>`), falling back to
`[a-z]SCENE=` / `[a-z]TAKE=` lines in the `bext` description (Zoom `zSCENE`, Sound Devices
`sSCENE`). It reads chunk headers only and seeks past `data`, including RF64 via `ds64`.
Recorder placeholders count as "not set": a date-time scene (`101026_140517`) or one matching
the file name. Numeric takes lose their leading zeros. A clip takes its scene/take from its first
matched file that has one. When the label is `scene-take`, that names the folder and the
sequence. Scene/take are always written to the reports and to each clipitem's `<logginginfo>`
(`scene`, `shottake`), which Premiere shows as Scene and Shot.

**Spoken slates** ([`slate.py`](footage_reconciler/slate.py), `--listen-slates`, or ticked in the
UI) run after matching:
1. **Audio:** for each matched clip, take the loudest non-silent file of its take, and decode
   30 s of it to 16 kHz mono. The window starts 18 s before the camera started (the sync offset).
2. **Transcription:** Whisper `small.en` (`Systran/faster-whisper-small.en`, int8), run
   directly through CTranslate2. The `faster-whisper` package isn't used: its `av` dependency
   doesn't build on Python 3.15. The log-mel features are a numpy port that matches
   faster-whisper's `FeatureExtractor` exactly. A prompt ("Camera speeding, sound speeding.
   Scene 12A, take 3. Mark.") steers the model towards slate wording. Decoding is greedy, at
   about 1.5–2 s per clip on Apple silicon. The model is cached by `huggingface_hub`, and
   nothing else is sent anywhere.
3. **Parsing:**
   - number words become digits, and phonetic letters after a number become letters
     ("21 apple" → 21A);
   - recognised forms: `scene X take N`, `take N scene X`, `X take N` (X must contain a digit),
     `X-N`, and `X N mark`. The earliest match wins.
   - letters-only scenes need the word "scene", so "I take…" isn't read as a slate.

Each clip gets up to three readings:
- **Recorder:** 30 s of the recorder file, from 18 s before the camera rolled.
- **Camera mic:** the camera's own audio, 0–30 s, skipped if silent.
- **Slate** ([`slate_video.py`](footage_reconciler/slate_video.py), `--read-slates-on-camera`,
  reader chosen with `--slate-reader`): 2 frames per second over the first 15 s, scaled to a
  long side of 1920. The nearest text under the printed SCENE and TAKE labels that parses as a
  value is taken (so a printed "Day/Night/Int/Ext" line or a date is skipped). Each value needs
  two frames that agree (the most common reading wins). Reading stops 4 frames after the slate
  leaves the shot. Readers, one module each, all returning `(text, confidence, x, y, w, h)`
  boxes normalised to 0–1 from the top left:
  - `apple` ([`ocr_apple.py`](footage_reconciler/ocr_apple.py)), the macOS default: Vision
    `VNRecognizeTextRequest`, accurate mode, no language correction;
  - `windows` ([`ocr_windows.py`](footage_reconciler/ocr_windows.py)), the Windows default:
    `Windows.Media.Ocr` with the user-profile languages. It returns whole lines, which are
    split into boxes wherever the gap between words is wider than one line height (otherwise
    "ROLL SCENE TAKE" is a single box);
  - `rapidocr` ([`ocr_rapid.py`](footage_reconciler/ocr_rapid.py)), any platform: RapidOCR
    (PP-OCR models on onnxruntime, about 30 MB downloaded on first use).

  The web UI offers the choice only on Windows (`/api/defaults` → `slate_readers`, each with
  the reason it can't be used, if any).

`slate.combine` picks the spoken reading in this order of preference: the one the written scene
agrees with, then the more specific one ("T3" over "3"), then one with a take, then the recorder.
The written scene then:
- adds a letter the voices dropped ("13" → "T13");
- corrects handwritten T read as 7 or 1 ("713" → T13) when the voices agree;
- supplies a missing take, as does a run-together call ("T32" with scene T3 → take 2).

`slate.resolve_across_clips` works on the clips in shooting order:
- splits run-together calls using scenes found elsewhere on the shoot;
- maps a slate-only "7xx" to Txx when that scene exists;
- maps a digits-only scene to a lettered one when exactly one lettered version appears within
  ±3 clips.

These are flagged `guess` in the review table.

On a real 42-clip shoot:
- recorder only: 25 clips labelled;
- with the camera mic and the slate on camera: 41, of which about 30 had two or three sources
  agreeing.

It takes about 10 s per clip on Apple silicon.

**Precedence:** user edits in the review table (`Analysis.overrides`; an empty scene clears the
label), then recorder metadata, then the spoken slate. Without ctranslate2, tokenizers or
huggingface_hub, the step is skipped and `slate_note` says why.

Reading slates from the picture (OCR of a clapperboard) is not implemented. Handwritten and
moving slates are unreliable to read, and it would need a large OCR dependency.

## Audio format (mono/stereo)

These options apply only to matched recorder files written into clip folders; camera files and
`_No Match` are always copied byte for byte. Conversion uses ffmpeg's `pan` filter, keeping the
same sample rate and PCM codec (non-PCM sources become `pcm_s24le` WAV), so offsets are unchanged.
Tests check this sample for sample. The `bext` fields are re-mapped from ffmpeg's demuxer names to
its muxer names (`origination_date`, `time_reference`, …). The `iXML` chunk is appended with its
`TRACK_LIST` removed. Output goes through a `.partial` file, with `-rf64 auto` for files over
4 GB.

- **mono:** a mono file is copied as is. A dual-mono stereo file becomes one channel. A true
  stereo file is split into `_L`/`_R`, and more channels into `_Ch1…N`. Premiere gets one mono
  track per file.
- **stereo:** a mono file gets `c0` on both sides, and files with 2 or more channels are copied.
  In the XML, each 2-channel file (camera included) is a single clipitem on a track with
  `premiereTrackType="Stereo"`; other tracks are marked `"Mono"`. Premiere's own xmeml export uses
  this attribute, and other apps ignore it. It has not been checked by importing into Premiere
  itself.

## Premiere Pro XML (FCP7 xmeml v4)

- **Sequences:** a "Synced Clips" bin with one sequence per clip, plus an "All Synced Clips"
  stringout (one per frame rate, with 1 s gaps). The video and all its audio are linked.
- **Timing:** sequence positions are whole frames. Exact sub-frame source offsets are in
  `pproTicksIn` / `pproTicksOut` (254,016,000,000 ticks per second).
- **File definitions:** every `<file>` is written out in full each time. Importers walk the
  document in different orders (OpenTimelineIO reads the stringout first), so a bare back-reference
  could be read before its definition. File ids include the frame rate.
- **Paths:** each sequence points at the copies inside its own clip folder.

## Web UI

`footage_reconciler/web.py` is a stdlib `http.server` bound to 127.0.0.1:8765 (it falls back to
any free port). It only answers requests addressed to its own host, and POSTs must be
`application/json`, which blocks other websites from driving it. Folder pickers use `osascript`
on macOS.

## Tests

```bash
.venv/bin/pytest
```

The tests build a synthetic shoot. It includes:
- recorder files, including a Zoom-style take with a silent input and a dual-mono mix;
- camera clips with degraded audio;
- a clip with silent camera audio, and a clip with no audio track;
- an unrelated recording;
- duplicate clip names, and AppleDouble junk files.

They check:
- the matches, with offsets accurate to 3 ms;
- the folder layout and the XML structure;
- byte-level copy progress;
- that the source files are unchanged byte for byte afterwards.
