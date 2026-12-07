# Footage Reconciler: Windows guide

**Footage Reconciler automatically matches each of your video clips with the sound file that
was recorded at the same time, and puts each pair together in its own folder.** It can also make a
file for **Adobe Premiere Pro** that gives you every clip already lined up with its sound.

> **Your original files are always safe.** The app never moves, renames, changes or deletes your
> original footage. It only makes **copies**.

This guide is for **Windows 10 and Windows 11** and assumes no technical experience. It covers
setting up, opening the app, and Windows-specific troubleshooting. The app itself looks and works
the same as on a Mac, so for using it, this guide links to the main [README](README.md).

---

## Contents

1. [One-time setup](#1-one-time-setup-about-15-minutes)
2. [Opening the app](#2-opening-the-app)
3. [Using the app](#3-using-the-app)
4. [Things that are different on Windows](#4-things-that-are-different-on-windows)
5. [Troubleshooting](#5-troubleshooting)

---

## 1. One-time setup (about 15 minutes)

You only need to do this once per computer. You need an internet connection.

### Step 1a: Download the app

1. Go to **https://github.com/dylangaines2017-lab/footage_audio_reconciler**
2. Click the green **Code** button, then **Download ZIP**.
3. Open your **Downloads** folder, **right-click** the ZIP file and choose **Extract All…**, then
   click **Extract**.

   > **Important:** don't open the files from inside the ZIP. Windows lets you look inside a ZIP
   > without extracting it, but the app won't run from there. Always use **Extract All** first.

4. You'll get a folder called something like `footage_audio_reconciler-main`. Move it somewhere
   you'll find it again, such as your **Documents** folder.

> If someone gave you the folder directly (on a drive or by email), just put it somewhere sensible
> and skip to step 1b.

### Step 1b: Open Terminal

You'll paste two commands into **Terminal**, a program that comes with Windows.

1. Click the **Start** button (or press the **Windows key**).
2. Type **Terminal**. On Windows 10, if nothing called Terminal appears, type **PowerShell**
   instead.
3. Click it to open it. A window with some text and a blinking cursor appears.

To run a command: copy it from this page, click into the Terminal window, **right-click** to paste
it (or press **Ctrl + V**), then press **Enter**.

### Step 1c: Install ffmpeg and Python

**ffmpeg** is free software that reads audio and video files. **Python** is what this app is
written in. Windows has a built-in installer called **winget** that installs both for you.

1. Paste this command and press **Enter**:

   ```
   winget install --id Gyan.FFmpeg -e
   ```

2. If it asks you to agree to terms ("Do you agree to all the source agreements terms?"), type
   **Y** and press **Enter**.
3. Wait until it says **Successfully installed**.
4. Paste this command and press **Enter**:

   ```
   winget install --id Python.Python.3.13 -e
   ```

5. If a box pops up asking *"Do you want to allow this app to make changes to your device?"*,
   click **Yes**.
6. Wait until it says **Successfully installed**.
7. **Restart your computer.** This makes sure Windows knows where the new programs are.

> **Install Python 3.13 as shown, even if a newer one exists.** The app reads the slate on camera
> with one of two readers (see [Reading the slate on camera](#reading-the-slate-on-camera)), and
> they need particular Python versions:
>
> | Python version | Windows' built-in reader | RapidOCR |
> |---|---|---|
> | 3.10 | ✗ | ✓ |
> | 3.11 – 3.14 (3.13 recommended) | ✓ | ✓ |
> | 3.15 | ✓ | ✗ not yet |
>
> RapidOCR relies on a part (onnxruntime) that isn't available for Python 3.15 yet. Everything
> else in the app works on any of these versions. If you already have a different version, the
> app tells you which reader can't be used and why. Just leave it if you don't need that reader.

> **"winget is not recognized…"?** Your Windows needs the free **App Installer**. Open the
> **Microsoft Store**, search for **App Installer**, install or update it, then try again.

**That's the setup done.**

---

## 2. Opening the app

1. Open the app's folder in **File Explorer**.
2. Double-click **`Footage Reconciler (Windows).bat`**.

   (If your computer hides file extensions, it shows as **Footage Reconciler (Windows)**, with the
   type "Windows Batch File".)

3. A black window opens. **The first time only**, it spends about a minute setting itself up.
   You'll see "Setting up for first use…".
4. Your web browser opens a page called **Footage Reconciler**. That's the app.

> **Keep the black window open while you use the app.** That window is the app running. The
> browser page is just how you control it. When you're finished, close the black window to quit.

### Security warnings the first time

Windows is careful with files downloaded from the internet. You may see one of these. Both are
expected, and you only need to deal with them once:

- **"Windows protected your PC"** (a blue box): click **More info**, then **Run anyway**.
- **"Open File – Security Warning"** ("The publisher could not be verified"): untick **Always
  ask before opening this file**, then click **Run**.
- **Windows Firewall asks whether Python may communicate on networks**: you can click **Cancel**.
  The app only talks to your own computer, so it doesn't need network access.

### The page didn't open?

Open your web browser yourself and go to **http://127.0.0.1:8765/**. This address only works on
your own computer, while the black window is open.

---

## 3. Using the app

Once the page is open, everything works exactly as described in the main guide:

- **[Using the app, step by step](README.md#4-using-the-app-step-by-step):** choosing folders,
  analysing, reviewing the matches and copying.
- **[What you get at the end](README.md#5-what-you-get-at-the-end):** the "Grouped Footage"
  folder.
- **[Opening your synced clips in Premiere Pro](README.md#6-opening-your-synced-clips-in-premiere-pro)**
- **[Why some files have no match](README.md#7-why-some-files-have-no-match-and-what-to-do)**
- **[Tips on set](README.md#8-tips-on-set-for-better-results)**

Section 4 below lists the few things that look different on Windows.

---

## 4. Things that are different on Windows

### Folder paths look different

Windows folder locations start with a drive letter and use backslashes, for example
**`E:\Shoots\Day 1\Video`**. External drives and memory cards get their own letter (`D:`, `E:`,
`F:` …), shown under **This PC** in File Explorer.

### Choosing folders

- **Browse…** opens the standard Windows "Browse For Folder" window. If you can't see it, it may be
  hidden behind your browser: check the taskbar at the bottom of the screen.
- **Or paste a path:** in File Explorer, **right-click** the folder (on Windows 10, hold **Shift**
  while right-clicking), choose **Copy as path**, then paste it into the box. The quote marks
  Windows adds around it are fine.

### "Show in File Explorer"

When copying finishes, the button to open the new folder is called **Show in File Explorer**
(on a Mac it says "Show in Finder").

### Quitting

Close the black window. If you press **Ctrl + C** in it instead, it asks *"Terminate batch job
(Y/N)?"*; type **Y** and press **Enter**.

### Premiere Pro on Windows

Import works the same way: **File → Import…** and choose **`Synced Clips - Premiere.xml`** from
the Grouped Footage folder.

The XML file remembers exactly where the files are, **including the drive letter**. If you later
plug the drive in and it gets a different letter (say `F:` instead of `E:`), Premiere will ask you
to locate the files. Point it at the first missing file, and it usually finds the rest
automatically.

### Reading the slate on camera

When **Label clips by scene & take** is ticked, a choice appears below it: **Read the slate on
camera with** one of these:

- **Windows' built-in reader** (the default) is the same text recognition the Snipping Tool uses.
  Nothing extra is downloaded.
- **RapidOCR** is a free reader that downloads about 30 MB the first time. In tests on a real
  shoot, it read about 60% as many handwritten scene names as the Mac's reader did, and nearly as
  many take numbers.

If many labels come out blank, try analysing again with the other reader. The app remembers your
choice. Either way, the spoken slate is still used, and you can check and edit every label before
copying. A reader shown in grey can't be used on this computer; hover over it to see why.

### Drives that were used on a Mac

Drives formatted on a Mac (exFAT) often contain hidden files whose names start with `._`. The app
ignores these automatically, so you don't need to delete them.

---

## 5. Troubleshooting

**The black window flashes up and disappears straight away**
You're probably running it from inside the ZIP file. Right-click the ZIP, choose **Extract All…**,
then use the `.bat` file in the extracted folder.

**The window says "ffmpeg isn't installed" or "Python 3.10 or newer isn't installed"**
1. Restart your computer, then try again. Newly installed programs often aren't found until you do.
2. If it still says that, open Terminal and run `ffmpeg -version` and `py --version`. Whichever
   one says "not recognized" needs installing again with
   [step 1c](#step-1c-install-ffmpeg-and-python).

**Typing `python` opens the Microsoft Store**
That's a Windows shortcut, not real Python. Install Python with
[step 1c](#step-1c-install-ffmpeg-and-python) and restart. The app looks for the real one
automatically.

**"Setup failed"**
Check you're connected to the internet, then double-click the `.bat` file again. It retries setup
automatically. On a work computer, a company firewall or proxy may block the download; ask your
IT department.

**"Didn't read slates on camera: …" above the results**
The reader you chose couldn't start. The message says why. Usually it's one of these:
- *needs Python 3.14 or older* or *needs Python 3.11 or newer*: see the Python version table in
  [step 1c](#step-1c-install-ffmpeg-and-python), or pick the other reader.
- *no text-recognition language installed*: open **Settings → Time & language → Language &
  region**, and add **English**.
- *isn't installed*: delete the `.venv` folder inside the app's folder, then double-click the
  `.bat` file again to redo setup.

**The browser says "can't reach this page"**
The app isn't running. Double-click `Footage Reconciler (Windows).bat` and keep its black window
open.

**Copying fails with "path too long" or "file not found" for files that do exist**
Windows has a limit on how long a full file location can be (about 260 characters). Choose an
output folder close to the top of a drive, such as **`E:\Synced`**, rather than one deep inside
other folders.

**"Not enough free space"**
The copies need as much space as your original footage. Choose an output folder on a drive with
more space.

**Copying is very slow**
Antivirus software checks every file as it's copied, which can slow large video copies down. Fast
external SSDs plugged into USB 3 (often blue) or USB-C ports help.

**Still stuck?**
Leave the black window open and send the person who gave you this app a screenshot of the black
window and the web page.

---

*Developers and command-line users: see [TECHNICAL.md](TECHNICAL.md). On Windows, use
`.venv\Scripts\footage-reconciler` in place of `.venv/bin/footage-reconciler`.*
