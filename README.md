# Footage Reconciler

**Footage Reconciler automatically matches each of your video clips with the sound file that
was recorded at the same time, and puts each pair together in its own folder.**

If you film with a camera and record sound on a separate recorder (a Zoom, Tascam, lav mics,
etc.), you end up with two piles of files: video clips in one folder and sound files in another.
Working out which sound file goes with which clip, and lining them up, is slow work. This app does
it for you, much like Premiere Pro's **Synchronize** button, but for a whole shoot at once.

It can also make a file for **Adobe Premiere Pro** that gives you every clip already lined up with
its sound, ready to edit.

> **Your original files are always safe.** The app never moves, renames, changes or deletes your
> original footage. It only makes **copies**.

This guide assumes no technical experience. It is written for a **Mac**.

> **On Windows?** Follow the **[Windows guide](README-Windows.md)** to set up and open the app,
> then come back here for [using the app](#4-using-the-app-step-by-step). The app works the same
> on both.

---

## Contents

1. [How it works, in plain English](#1-how-it-works-in-plain-english)
2. [One-time setup](#2-one-time-setup-about-15-minutes)
3. [Opening the app](#3-opening-the-app)
4. [Using the app, step by step](#4-using-the-app-step-by-step)
5. [What you get at the end](#5-what-you-get-at-the-end)
6. [Opening your synced clips in Premiere Pro](#6-opening-your-synced-clips-in-premiere-pro)
7. [Why some files have no match, and what to do](#7-why-some-files-have-no-match-and-what-to-do)
8. [Tips on set for better results](#8-tips-on-set-for-better-results)
9. [Troubleshooting](#9-troubleshooting)
10. [Glossary](#10-glossary)

---

## 1. How it works, in plain English

Almost every camera records some sound through its own small built-in microphone, even when you
use a separate sound recorder. That sound is usually poor quality, but it's the same sound
the recorder heard: the same voices, claps and footsteps, at the same moments.

The app listens to the camera's sound for each clip and searches all your recorder's files for the
same pattern of sounds. When it finds where the patterns line up, it knows:

- **which** sound file belongs to that clip, and
- **exactly where** in that sound file the clip starts. This is called the **offset**. The app
  measures it very precisely, to a fraction of a single video frame.

Then it copies the clip and its matching sound files into a folder named after the clip.

**Matching is done by sound.** The app doesn't need filenames, timestamps or timecode, so it still
works when your camera's clock is set wrong, which is very common.

**The one exception: clips where the camera's microphone was off.** With no camera sound there's
nothing to listen for, so for those clips only, the app falls back on the clock times stamped
in the files. It learns how far apart the camera's clock and the recorder's clock are from all the
clips it *did* match by sound. Then it works out which recording was running when each silent
clip was filmed. This is less precise (usually within a second or two), so these clips are
clearly marked for you to check (see
[section 7](#7-why-some-files-have-no-match-and-what-to-do)).

---

## 2. One-time setup (about 15 minutes)

You only need to do this once per computer. You need an internet connection, and the password you
use to log in to your Mac.

### Step 2a: Download the app

1. Go to **https://github.com/dylangaines2017-lab/footage_audio_reconciler**
2. Click the green **Code** button, then **Download ZIP**.
3. Open your **Downloads** folder and double-click the ZIP file to unzip it. You'll get a folder
   called something like `footage_audio_reconciler-main`.
4. Move that folder somewhere you'll find it again, such as your **Documents** folder. You can
   rename it if you like.

> If someone gave you the folder directly (on a drive, or by AirDrop), just put it somewhere
> sensible and skip to step 2b.

### Step 2b: Open Terminal

The next steps use **Terminal**, an app that comes with every Mac. You'll only use it to paste in a
couple of commands.

1. Press **Command (⌘) + Space** to open Spotlight search.
2. Type **Terminal** and press **Return**.
3. A window with some text and a blinking cursor appears. This is where you paste commands.

To run a command: copy it from this page, click into the Terminal window, paste it with
**⌘ + V**, then press **Return**.

### Step 2c: Install Homebrew (a free tool installer)

Homebrew is a free, widely used tool that installs other software for you. Skip this step if you
already have it. To check, paste `brew --version` into Terminal and press Return; if you see a
version number, you have it.

1. Paste this into Terminal and press **Return**:

   ```
   /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
   ```

   (This is the official command from **https://brew.sh**, so you can check it there.)

2. When asked for your **password**, type your Mac login password and press **Return**.
   **Nothing will appear as you type.** No dots, no stars. That's normal; just type it and press
   Return.
3. If it says **"Press RETURN to continue"**, press **Return**.
4. Wait. This can take 5–10 minutes.
5. **Important:** when it finishes, read the end of the text. If it shows a section called
   **"Next steps"** with commands to run, copy and run each of those commands as well. Without
   them, the next step won't work.
6. Close the Terminal window, then open a new one (step 2b) so it picks up the change.

### Step 2d: Install ffmpeg and Python

**ffmpeg** is free software that reads audio and video files. **Python** is what this app is
written in. Paste this into Terminal and press **Return**:

```
brew install ffmpeg python
```

Wait until it finishes and you see the blinking cursor again. This can take a few minutes.

**That's the setup done.** You can close Terminal.

---

## 3. Opening the app

1. Open the app's folder in Finder.
2. Double-click **`Footage Reconciler.command`**.
3. A Terminal window opens. **The first time only**, it spends about a minute setting itself up.
   You'll see "Setting up for first use…".
4. Your web browser opens a page called **Footage Reconciler**. That's the app.

> **Keep the Terminal window open while you use the app.** That window is the app running. The
> browser page is just how you control it. When you're finished, close the Terminal window to quit.

### "Apple could not verify…" / "unidentified developer" warning

The first time you double-click it, your Mac may block the file, because it was downloaded from the
internet and isn't from the App Store. To allow it:

- **Newer macOS (Sequoia, 15 or later):**
  1. Click **Done** on the warning.
  2. Open **System Settings → Privacy & Security**, then scroll down.
  3. Next to the message about `Footage Reconciler.command`, click **Open Anyway**.
  4. Confirm with your password.
- **Older macOS:** hold **Control** and click the file, choose **Open**, then click **Open**
  again in the box that appears.

You only need to do this once.

### The page didn't open?

Open your web browser yourself and go to **http://127.0.0.1:8765/** (you can copy the address
from the Terminal window). This address only works on your own computer, while the Terminal
window is open.

---

## 4. Using the app, step by step

The page has three numbered sections. You work down from top to bottom.

### Before you start

- **Plug in your drives,** and make sure you know where your video files and your sound files are.
- **Put the video and sound in two separate folders.** It's fine if they have folders inside
  them, like the folder structure on a camera card or a recorder's folder per take. The app looks
  inside sub-folders too.
- **Check you have enough free space where the copies will go.** The app copies everything, so
  you need at least as much free space as your footage takes up. It checks before it starts
  copying, and tells you if there isn't enough.

### Section 1: Sources

1. Next to **Video folder**, click **Browse…** and choose the folder containing your video clips.
2. Next to **Audio folder**, click **Browse…** and choose the folder containing your sound files.

   (You can also type or paste a folder path into the boxes instead.)

3. **Label clips by scene & take** (ticked by default): the app works out each clip's scene and
   take from the slate, and names the clip's folder (and its Premiere sequence) after it, e.g.
   `Sc12 Tk3 - A7s30360`. It listens for the slate being called out ("scene 12, take 3",
   "12 apple take 2", "T5-2, mark"), and also reads the slate on camera. See "Scene and take
   labels" below. (On Windows you can choose which reader reads the slate; see the
   [Windows guide](README-Windows.md#reading-the-slate-on-camera).) Untick it to keep the clips' own names. This is the only place this is
   set.
4. Click **Analyze**.

The app now listens to every file. A progress bar shows what it's doing: **Reading audio**,
**Comparing**, **Fine-tuning** and **Finding the slate**. On a typical shoot of around 50 clips
this takes 3–8 minutes with labelling on, or about 1 minute with it off. Large shoots or slow drives take longer. **Nothing is copied yet.**

#### Scene and take labels

With **Label clips by scene & take** ticked, the app uses speech recognition (like dictation on your
phone) to look for a slate being called out. For each clip it checks two things:
- the start of the **sound recorder's** file;
- the start of the **camera's own audio**. Whoever calls the slate usually stands by the
  camera, so the camera mic often hears it more clearly.

On a Mac, it adds a third check: it reads the clapperboard in the
first 15 seconds of the clip. It's good at handwritten scene names like `T13` or `M-3`, and less
good at a lone handwritten take number.

The app then combines what the three said:
- **Voices give the take.** Spoken calls are the most reliable source for the take number.
- **The written slate settles the scene name.** If the voices said "13" but the slate shows
  `T13`, it uses T13.
- **The rest of the shoot fills in unclear calls.** For example, "T32" said quickly becomes scene
  T3, take 2 when T3 is a scene on the shoot. A scene heard as "14" between takes of T14 becomes
  T14. These are marked **guess — check** in the review table.

All of this runs on your computer and nothing is uploaded. **The first time**, it downloads a
speech model of about 470 MB, so you need an internet connection then.

On one real shoot of 42 clips, listening to the recorder alone labelled 25. Adding the camera mic
and the slate on camera labelled 41. It isn't perfect: it can mishear a letter or misread
handwriting (a handwritten T can look like a 7). So **every clip has Scene and Take boxes in the
review table**:
- **Check and correct them** before copying, especially any marked **guess — check**. Under
  each box is what each source said, e.g. *recorder: "scene 13, take 7" · camera mic: "13, take
  7" · slate: "scene T13, take 7"*.
- **Fill in** any that are blank.
- **Clear the Scene box** to keep a clip's own name.

If the sound recordist typed the scene and take into the recorder, those are used instead of
anything heard.

#### Advanced options (you usually don't need these)

Click **Advanced options** to see:

| Option | What it does | When to change it |
|---|---|---|
| **Min. confidence** | How sure the app must be before it calls something a match. Default is **9**. | Leave it alone unless you know why. Lower it (to 7–8) if obviously correct matches are being missed; raise it if wrong matches appear. |
| **Include sub-folders** | Look inside folders within your chosen folders. On by default. | Turn off only if you want to ignore sub-folders. |
| **Only the best-matching recording (take) per clip** | If more than one recorder matched a clip, keep only the best one. | Turn on if you used a backup recorder and only want the main one. |

### Section 2: Review matches

When the analysis finishes, you see a summary: **clips matched**, **audio files used**,
**unmatched video** and **unmatched audio**. Below it is a table:

| Column | Meaning |
|---|---|
| **Video clip** | The name of the video file. |
| **Synced audio** | The sound file(s) that go with it. |
| **Offset** | Where the clip starts inside the sound file, as minutes:seconds. **+0:07.020** means the clip starts 7.02 seconds into the sound file (the recorder started first). A **minus** number means the camera started first. |
| **Confidence** | How strong the match is (see below). |

What you might see in the **Confidence** column:

- **A green number:** a strong match. Nothing to check.
- **An amber number:** a real match, but a weaker one. Worth a quick look in your editing
  software.
- **"same take":** this file was recorded at the same moment as the matched file, as another
  input on the same recorder (for example `Tr1`, `Tr2` and `TrLR` from a Zoom). It belongs to the
  same take, so it's included automatically.
- **"silent":** this recorder input was recorded but contains no sound (an unused input). It's
  still copied into the folder so the take stays complete, but it's left out of the Premiere
  timeline.
- **"clock ±2s"** (the number varies): the camera's microphone was off for this clip, so it was
  placed using the camera's clock instead of by sound. It's in the right recording, but the timing
  is only approximate, typically within a second or two. **Check these by eye** in your editor,
  lining up on a clap or a word. A note above the table says how many clips this applies to.

Below the table, **Unmatched video** and **Unmatched audio** list the files that didn't find a
partner, each with a short reason. [Section 7](#7-why-some-files-have-no-match-and-what-to-do)
explains what each reason means.

**Nothing has been copied yet.** If the results look wrong, you can change folders or options and
click **Analyze** again.

### Section 3: Copy into grouped folders

1. **Output folder:** choose where the new folder should be created. This is filled in for you
   (the folder that contains your video folder), but you can click **Browse…** to choose a
   different one. An external drive with plenty of space is a good choice.
2. **Recorder audio:** how the sound files are written into each clip folder.
   - **Original** (the default): copied exactly as recorded.
   - **Mono:** one mono file per microphone. Stereo files are split into two files ending `_L`
     and `_R`. A stereo file whose left and right are identical (like a Zoom `TrLR` mix) becomes a
     single mono file. In Premiere, each one gets its own mono track.
   - **Stereo:** every file is stereo. A mono file gets the same sound on both sides. In Premiere,
     each file sits on one stereo track.

   Only the copies change; your original sound files are never touched. Timing, sample rate and
   quality stay exactly the same, so sync isn't affected, and the recorder's timestamps and scene
   and take notes are kept in the new files. Camera clips, and sound files that matched no clip
   (in `_No Match`), are always copied unchanged.
3. **Create Premiere Pro XML with synced sequences:** leave this ticked if you edit in Premiere
   Pro (see [section 6](#6-opening-your-synced-clips-in-premiere-pro)).
4. **Mute camera audio in those sequences:** tick this if you don't want to hear the camera's
   built-in mic in Premiere. The camera audio is still there, just switched off, so you can turn it
   back on.
5. Click **Copy & group files**.

A progress tracker appears underneath and shows:
- **the stage:** Copy files → Sync reports → Premiere XML;
- **the bar:** how far through the job is, as a percentage;
- **files:** how many have been copied, e.g. *12 / 40*;
- **data:** how much has been copied, e.g. *3.2 GB / 18.4 GB*;
- **speed and time left;**
- **the file being copied right now.**

When it's done, the bar turns green and says **✓ Grouping complete**. Click **Show in Finder** to
open the new folder.

> You can run it as many times as you like. Each run creates a brand-new folder with the date and
> time in its name. Nothing is ever overwritten.

### Quitting

Close the Terminal window (or click into it and press **Control + C**). The browser page stops
working once the app is closed; that's expected. To use it again, double-click
`Footage Reconciler.command`.

---

## 5. What you get at the end

Inside the output folder you chose, there's a new folder named with the date and time, for example
**`Grouped Footage 2026-12-04 14-30-00`**:

```
Grouped Footage 2026-12-04 14-30-00/
│
├── A7s30360/                        ← one folder per matched clip, named after the clip
│   ├── A7s30360.MP4                    the video clip (a copy)
│   ├── 101026_080014_Tr1.WAV           its sound files (copies)
│   ├── 101026_080014_Tr2.WAV
│   ├── 101026_080014_TrLR.WAV
│   └── sync_info.json                  the exact offsets (for reference)
│
├── A7s30361/
├── …
│
├── _No Match/                       ← everything that didn't find a partner
│   ├── Video/                          clips with no matching sound
│   └── Audio/                          sound files that matched no clip
│
├── Synced Clips - Premiere.xml      ← open this in Premiere Pro (section 6)
├── sync_report.csv                  ← a spreadsheet of every match (opens in Excel, Numbers or Google Sheets)
└── sync_report.json                 ← the same information, for software
```

- **Every video and sound file from your two source folders ends up somewhere** in here: either in
  a clip's folder or in `_No Match`. (Other files, like camera metadata files and hidden system
  files, are skipped.)
- **Clips with the same name:** if two clips share a name (for example from two camera cards), the
  second folder gets " (2)" added to its name.
- **One sound file, several clips:** if one long recording covers several clips, it's copied into
  each of those clips' folders.

---

## 6. Opening your synced clips in Premiere Pro

1. Open (or create) a project in Premiere Pro.
2. Choose **File → Import…**
3. Go to your new **Grouped Footage …** folder and choose **`Synced Clips - Premiere.xml`**.
4. Click **Import**.

In your Project panel you'll find:

- **A bin called "Synced Clips"** with one sequence per clip, named like *"A7s30360 (synced)"*.
  Open one, and the video is on the top video track, with the camera sound and the recorder sound
  on the audio tracks below. Everything is already lined up and linked together.
- **An "All Synced Clips" sequence** with every synced clip one after another and a one-second gap
  between them. It's handy for watching everything through.

Some things worth knowing:

- **It uses the copies.** The XML points to the copied files in the Grouped Footage folder, not
  your originals. Keep the Grouped Footage folder where it is, or Premiere will ask you to locate
  ("relink") the files.
- **Sync is very precise.** It's accurate to a tiny fraction of a frame, more precise than lining
  clips up by hand.
- **Fewer tracks where possible.** Stereo files whose left and right sides are identical (common
  with cameras and with a recorder's "LR" mix file) take one track instead of two. Silent recorder
  inputs are left off.

**Using DaVinci Resolve?** It can usually import the same XML file: **File → Import → Timeline**.

---

## 7. Why some files have no match, and what to do

Every unmatched file is listed in the app with a reason, and copied to the `_No Match` folder.
The reason will be one of these:

### Clips with a silent camera mic

When a clip's camera sound is silent (the microphone was off, turned all the way down, or
unplugged), there's nothing to match by sound. The app then **automatically** tries the
clock-based fallback described in [section 1](#1-how-it-works-in-plain-english). If that works,
the clip **is** matched: it appears in the table with an amber **clock** label, and in Premiere its
sequence is named *"… (clock sync - check)"*. Slide the sound until it lines up, using a clap or a
spoken word.

If the fallback can't place the clip, it stays unmatched with one of these reasons:

- **"camera audio is silent … no recorder take was running at that time"**: the recorder
  wasn't recording when this clip was filmed, so there's no sound to match.
- **"camera audio is silent … camera-clock fallback not possible"**: the fallback needs two
  things. The recorder's files must contain their recording time (most professional recorders,
  such as Zoom, Tascam and Sound Devices, do this automatically), and at least 3 other clips from
  the shoot must have matched by sound, so the app can work out the clock difference. Sync these
  clips by hand using a clap or slate.

If you can, keep the camera mic on next time (see
[section 8](#8-tips-on-set-for-better-results)).

### "no clear match: best candidate … fits about as well at other offsets"

**What it means:** the camera has sound, but the closest recorder file sounds only vaguely
similar. No single spot stands out clearly, so the app refuses to guess. Usually this means **the
recorder wasn't running when this clip was filmed**. Common examples:
- test shots;
- clips filmed before the sound recorder was switched on;
- clips from a different day that were left on the card;
- a clip that started just after the recorder was stopped.

**What to do:** usually nothing, because there was no separate sound for it. If you're sure there
should be one, check that file is in your audio folder.

### "no audio matched (best confidence … < 9)"

**What it means:** nothing sounded even slightly similar. Most often this means the clip's sound
file isn't in the audio folder, or the recorder wasn't rolling.

**What to do:** check the sound file exists and is inside the audio folder you selected. If the
camera audio is very noisy (wind, music) and you're sure the right file is there, try lowering
**Min. confidence** to 7 or 8 under Advanced options and click **Analyze** again.

### "no audio track"

The video file has no sound at all. Some slow-motion and high-frame-rate modes don't record
sound. These clips can't be matched by sound.

### "did not match any video" (in Unmatched audio)

A recording that no clip matched. Very short recordings (a few seconds) are usually false starts
or tests. Longer ones may belong to a clip whose camera sound was silent (see the first reason
above), or to something filmed on another camera that isn't in your video folder.

### A real example

On one shoot of 49 clips, the app matched 38 by sound. Then:
- **4 clips had the camera mic off.** The clock fallback placed all 4 in the right recordings.
  As a test, the same method was tried on the 38 clips whose correct answer was known from sound.
  It picked the right recording every time, and its timing was typically within half a second
  (2 seconds at worst).

That left 7 unmatched clips:
- **4 clips:** test shots from before the shoot (earlier days, or the night before), left on
  the card.
- **3 clips:** filmed in gaps when the recorder wasn't running. One started just 5 seconds after
  a recording had stopped.
- **13 unmatched recordings:** 7 were very short false starts (2–18 seconds) and 4 belonged to the
  silent-camera clips above (and were used once the fallback placed those). The last 2 were a
  sound check and a take that stopped just before the camera rolled.

---

## 8. Tips on set for better results

- **Keep the camera's built-in microphone on.** Even terrible camera sound is perfect for syncing.
  This is the single most important thing.
- **Start the sound recorder before the camera, and stop it after.** Then every clip is fully
  covered by a recording.
- **Clap or use a slate at the start of each take.** It gives the app (and you) a sharp, easy
  sound to line up on, and lets you sync by eye if the camera sound is ever missing.
- **Set the camera's date and time correctly.** The app doesn't need the clock to be *right*, only
  steady, since it works out the difference itself. But a correct clock makes clips easier to find
  when you're syncing by hand.
- **Call the slate out loud, close to the sound recorder's microphone,** at the start of every
  take: "Scene 12 apple, take 3, mark." Clear, consistent wording gives the best labels. Even
  better, also type the scene and take into the recorder if it supports that. The app reads the
  sound, not the writing on a clapperboard.
- **Keep each recorder take's files together.** Don't rename or separate them (e.g. `_Tr1`,
  `_Tr2`, `_TrLR`). The app recognises them as one take from their shared name.

---

## 9. Troubleshooting

**Double-clicking `Footage Reconciler.command` does nothing, or opens it in a text editor**
Hold **Control**, click the file, and choose **Open With → Terminal**. If that's not offered, see
the "Apple could not verify" section in [section 3](#3-opening-the-app).

**The Terminal window says "ffmpeg isn't installed" or "Python 3.10 or newer isn't installed"**
Do [step 2d](#step-2d-install-ffmpeg-and-python). If Terminal says `brew: command not found`, do
[step 2c](#step-2c-install-homebrew-a-free-tool-installer) first, including its "Next steps"
commands.

**"Setup failed"**
Check you're connected to the internet, then double-click `Footage Reconciler.command` again. It
retries setup automatically.

**The browser says "can't connect" or "site can't be reached"**
The app isn't running. Double-click `Footage Reconciler.command` and keep its Terminal window open.

**"Not enough free space"**
The copies need as much space as your original footage. Choose an output folder on a drive with
more free space (an external drive is ideal), or free up some space.

**"Output folder must not be inside a source folder"**
Choose an output folder that isn't inside your video or audio folders. Otherwise the copies would
mix with your originals.

**The Browse… buttons don't do anything**
A folder window may have opened *behind* your browser. Check your Dock or use **⌘ + Tab**. You can
also type or paste the folder path into the box instead. To get a folder's path, select it in
Finder, then hold **Option** and choose **Edit → Copy "…" as Pathname** from the menu bar.

**A match looks wrong in Premiere**
Check its confidence in the app or in `sync_report.csv`. Amber (lower) scores are the ones to
double-check. If a wrong match keeps appearing, raise **Min. confidence** (Advanced options) and
analyse again. If the sound is slightly off, check the camera clip's frame rate matches your
sequence settings.

**It's slow**
Most of the time goes on reading files. Slow USB drives, network drives, and drives that are also
being copied to at the same time slow things down. Copying to a fast external SSD helps.

**Still stuck?**
Leave the Terminal window open and send the person who gave you this app a screenshot of the
Terminal window and the web page.

---

## 10. Glossary

| Word | Meaning |
|---|---|
| **Sync / syncing** | Lining up separately recorded sound with video, so lips match words. |
| **Dual-system sound** | Recording sound on a separate device instead of (or as well as) the camera. |
| **Scratch audio** | The rough sound recorded by the camera's own microphone, used as a guide. |
| **Offset** | How far into the sound file the video clip begins. |
| **Take** | One recording on the sound recorder, from pressing record to pressing stop. A multi-track recorder saves several files per take, one per input. |
| **Track** | One lane of sound in an editing timeline. |
| **Confidence** | How strongly the sound of a clip and a recording match. Higher is more certain. |
| **Dual mono** | A stereo file whose left and right sides are identical. It needs only one track. |
| **XML** | A file format editing programs use to share timelines. Premiere Pro imports it to rebuild your synced sequences. |
| **Terminal** | A built-in Mac app for typing commands. The app runs inside it. |
| **Homebrew** | A free tool that installs software like ffmpeg and Python on a Mac. |
| **ffmpeg** | Free software that reads and converts audio and video files. |

---

*Developers and command-line users: see [TECHNICAL.md](TECHNICAL.md).*
