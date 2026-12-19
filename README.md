# Framewright

A free video editor for Windows, Mac and Linux. No account, no watermark, no subscription: every feature is available to everyone.

![Framewright with three clips and a cube transition on the timeline](docs/screenshot.jpg)

**Contents:** [Download](#download) · [Requirements](#requirements) · [Install](#install) · [Your first video](#your-first-video) ·
[What it can do](#what-it-can-do) · [Tutorials](#tutorials) · [Update and remove](#update-and-remove) · [Problems](#problems) · [Privacy](#privacy) · [For developers](#for-developers) · [Licence](#licence)

## Download

Go to **[Releases](https://github.com/philrome/framewright/releases/latest)**. Under **Assets**, download the one file for your computer:

| Your computer | File to download | Size |
|---|---|---|
| Windows 10 or 11 | `Framewright-0.16.1-win64.msi` | 226 MB |
| Mac with an Apple chip (M1 or newer) | `Framewright-0.16.1-mac-apple-chip.dmg` | 221 MB |
| Ubuntu, Linux Mint, Debian | `framewright_0.16.1_amd64.deb` | 214 MB |
| Fedora and other Linux | `Framewright-0.16.1-linux-x64.tar.gz` | 295 MB |

A newer version has a higher number in its name. You do not need "Source code (zip)" or "Source code (tar.gz)": those are for developers.

Nothing else has to be installed. FFmpeg, Python and everything else the app needs are inside.

## Requirements

| | |
|---|---|
| **Windows** | Windows 10 or 11, 64-bit |
| **Mac** | Apple chip (M1 or newer), macOS 15 or newer. Macs with an Intel chip are not supported |
| **Linux** | 64-bit Intel or AMD processor, and a system as new as Ubuntu 24.04, Linux Mint 22, Debian 13 or Fedora 40 |
| **Memory** | 8 GB is a sensible minimum. Editing several 4K clips at once can use about 6 GB for the app alone |
| **Disk** | 1 GB for the app, and room for your videos |
| **Graphics** | Any graphics card with OpenGL 3.3. Without one the app still works, but slowly |
| **Internet** | Only for free music, sound effects and stock photos and videos, and once to download the speech model for automatic captions |

## Install

### Windows

1. Open the `.msi` file you downloaded.
2. Windows may say "Windows protected your PC", because the app is not signed by a company that Microsoft knows. Choose **More info**, then **Run anyway**.
3. Follow the installer. It installs for you alone, so it needs no administrator.
4. Start **Framewright** from the Start menu.

### Mac

1. Open the `.dmg` file and drag **Framewright** onto **Applications**.
2. Open Framewright from Applications. macOS refuses it the first time, because the app is not signed by a developer that Apple knows. Close that message.
3. Open **System Settings > Privacy & Security**, scroll down, and choose **Open Anyway** beside Framewright. You do this only once.

### Ubuntu, Linux Mint, Debian

Open the `.deb` file with your software installer, or in a terminal in the folder of the download:

```sh
sudo apt install ./framewright_0.16.1_amd64.deb
```

Then start **Framewright** from the menu of your desktop.

### Fedora and other Linux

This installs for you alone, without administrator rights:

```sh
tar -xzf Framewright-0.16.1-linux-x64.tar.gz
sh Framewright-0.16.1/install.sh
```

Then start **Framewright** from the menu of your desktop.

### Older Linux, with Docker

If your Linux is too old for the packages, the app also comes as a container. It has no sound.

```sh
xhost +local:
docker run --rm -e DISPLAY -v /tmp/.X11-unix:/tmp/.X11-unix --device /dev/dri \
  -v "$HOME/Videos:/home/editor/Videos" -v framewright:/home/editor/.local ghcr.io/philrome/framewright
```

Your folder `Videos` is also in the container, so put your footage there and export to it. The first line lets programs on your own computer open windows.
Undo it afterwards with `xhost -local:`.

## Your first video

1. Click **Import media** in the Library on the left, and choose your videos, photos and music.
2. Double-click a clip to put it on the timeline, or drag it there.
3. Make it shorter: click in the ruler where the good part ends, press **S** to split, click the part you do not want, and press **Delete**.
4. Open **Transitions**, **Effects**, **Filters** or **Text** in the Library, and drag one onto a clip. Its settings are in **Details** on the right.
5. Press **Space** to watch it.
6. Save your project with **Ctrl+S** (**⌘S** on a Mac).
7. Click **Export** at the top right, choose where to save it, and click **Export**.

Your own files are never changed. The complete **[guide](framewright/guide.md)** explains every part, and is also in the app under **Help**. Press **F1** in the app for all shortcuts.

## What it can do

- **Timeline:** as many tracks as you need, split, trim, groups, compound clips, markers, speed, reverse and freeze
- **Picture:** crop, straighten, stabilise, 21 blend modes, adjustment layers, masks with a pen, keyframes with curves
- **Looks:** 93 effects, 59 transitions, 43 filters, colour wheels, curves, LUTs and scopes
- **Text:** ready-made styles, animated titles, automatic captions from speech, subtitle files, stickers, shapes and emoji
- **Sound:** mixer, sound effects, voice changer, voice recording, text to speech, and music that steps back under speech
- **Smart tools:** motion tracking, background removal for people, green screen, hiding faces, changing a wide video into a vertical one
- **Free material:** search for music, sound effects, photos and videos inside the app, with their credits
- **Export:** H.264, H.265 and AV1, sizes for YouTube, TikTok, Instagram and Facebook, sound only, and a queue

What is not included, and the known limits, are at the end of the [guide](framewright/guide.md#not-included).

## Tutorials

81 short videos, 78 minutes in all, show every feature. They are in English with subtitles. Watch them in order in the
**[Framewright Tutorials playlist on YouTube](https://www.youtube.com/playlist?list=PLazb4aWtSKTg)**,
click a title to download it, or find them all under
**[Tutorials](https://github.com/philrome/framewright/releases/tag/tutorials)** in the releases. Are you new? Watch 1 and 2 first.

They were recorded on Windows. On a Mac and on Linux the app looks the same; on a Mac, use ⌘ where they say Ctrl. The first one installs the app on Windows, so follow
[Install](#install) above for the others.

<details>
<summary><b>Show all 81 tutorials</b></summary>

**Installation and basics**

| | Tutorial | What you learn | Length | YouTube |
|---|---|---|---|---|
| 1 | [Install Framewright and take the tour](https://github.com/philrome/framewright/releases/download/tutorials/001_Install_and_tour.mp4) | Install, start and find your way around | 1:51 | [Watch](https://youtu.be/g6pED_QpjII) |
| 2 | [Your first edit, from import to export](https://github.com/philrome/framewright/releases/download/tutorials/002_Your_first_edit.mp4) | Make a whole short video | 1:41 | [Watch](https://youtu.be/4DybZ0nitYk) |
| 3 | [Projects, saving and recovery](https://github.com/philrome/framewright/releases/download/tutorials/003_Projects_saving_recovery.mp4) | Start projects correctly and never lose work | 1:30 | [Watch](https://youtu.be/A3K-8S7DlHk) |

**Media**

| | Tutorial | What you learn | Length | YouTube |
|---|---|---|---|---|
| 4 | [Import and organise media](https://github.com/philrome/framewright/releases/download/tutorials/004_Import_and_organise.mp4) | Bring in footage and keep it tidy | 1:29 | [Watch](https://youtu.be/zBG5E9-RcI0) |
| 5 | [Smooth playback with large footage](https://github.com/philrome/framewright/releases/download/tutorials/005_Smooth_playback.mp4) | Keep 4K footage fluid | 1:08 | [Watch](https://youtu.be/RCoBWnIrzM0) |
| 6 | [Free stock photos and videos](https://github.com/philrome/framewright/releases/download/tutorials/006_Free_stock_media.mp4) | Find and credit free material | 1:05 | [Watch](https://youtu.be/vAsasqbGDFs) |

**Timeline editing**

| | Tutorial | What you learn | Length | YouTube |
|---|---|---|---|---|
| 7 | [Playback and moving through time](https://github.com/philrome/framewright/releases/download/tutorials/007_Playback_and_time.mp4) | Get to any frame quickly | 1:05 | [Watch](https://youtu.be/0XvDd_9HxGA) |
| 8 | [The timeline: add, move and trim clips](https://github.com/philrome/framewright/releases/download/tutorials/008_Timeline_basics.mp4) | Build a sequence | 1:09 | [Watch](https://youtu.be/1BTLI8_PBsg) |
| 9 | [Select, copy, group and mark](https://github.com/philrome/framewright/releases/download/tutorials/009_Select_copy_group.mp4) | Work on several clips at once | 1:08 | [Watch](https://youtu.be/A9knfmx_qcE) |
| 10 | [Tracks: layers, mute, solo and lock](https://github.com/philrome/framewright/releases/download/tutorials/010_Tracks.mp4) | Control each track | 1:00 | [Watch](https://youtu.be/3A-e9BkTCAk) |
| 11 | [Compound clips](https://github.com/philrome/framewright/releases/download/tutorials/011_Compound_clips.mp4) | Treat many clips as one | 0:51 | [Watch](https://youtu.be/Jr4r3c_vZyY) |
| 12 | [Speed, reverse and freeze](https://github.com/philrome/framewright/releases/download/tutorials/012_Speed_reverse_freeze.mp4) | Change time | 1:15 | [Watch](https://youtu.be/cwjGmh6kCiA) |
| 13 | [Split a film into its scenes](https://github.com/philrome/framewright/releases/download/tutorials/013_Split_into_scenes.mp4) | Find cuts automatically | 0:43 | [Watch](https://youtu.be/IEkxWuRffFU) |

**Transform and compositing**

| | Tutorial | What you learn | Length | YouTube |
|---|---|---|---|---|
| 14 | [Position, size and rotation](https://github.com/philrome/framewright/releases/download/tutorials/014_Position_size_rotation.mp4) | Place a clip in the frame | 1:09 | [Watch](https://youtu.be/pO199nvuDOk) |
| 15 | [Crop and straighten](https://github.com/philrome/framewright/releases/download/tutorials/015_Crop_and_straighten.mp4) | Keep only what matters | 1:11 | [Watch](https://youtu.be/CGrgWOAJwoc) |
| 16 | [Opacity and blend modes, part 1](https://github.com/philrome/framewright/releases/download/tutorials/016_Blend_modes_1.mp4) | Mix layers | 1:06 | [Watch](https://youtu.be/SuXwEDT3XH8) |
| 17 | [Opacity and blend modes, part 2](https://github.com/philrome/framewright/releases/download/tutorials/017_Blend_modes_2.mp4) | Mix layers | 0:57 | [Watch](https://youtu.be/Re9I4i-cpjw) |
| 18 | [Adjustment layers and solid colours](https://github.com/philrome/framewright/releases/download/tutorials/018_Adjustment_layers.mp4) | Change everything below at once | 0:48 | [Watch](https://youtu.be/asHIntEacwU) |
| 19 | [Change shape: vertical, square and wide](https://github.com/philrome/framewright/releases/download/tutorials/019_Change_shape.mp4) | One edit for every platform | 1:05 | [Watch](https://youtu.be/Tx-ei9AQPRk) |
| 20 | [Steady a shaky video](https://github.com/philrome/framewright/releases/download/tutorials/020_Stabilise.mp4) | Stabilise | 0:51 | [Watch](https://youtu.be/RXYFwpVweXg) |

**Masking**

| | Tutorial | What you learn | Length | YouTube |
|---|---|---|---|---|
| 21 | [Masks: rectangle and ellipse](https://github.com/philrome/framewright/releases/download/tutorials/021_Masks_rectangle_ellipse.mp4) | Show part of a clip | 0:54 | [Watch](https://youtu.be/rzeRd7pNjPg) |
| 22 | [Masks: the pen tool and Bezier curves](https://github.com/philrome/framewright/releases/download/tutorials/022_Masks_pen.mp4) | Draw any shape | 0:55 | [Watch](https://youtu.be/fiM2G8WjjK4) |
| 23 | [Masks: combine, invert and limit effects](https://github.com/philrome/framewright/releases/download/tutorials/023_Masks_combine.mp4) | Use several masks together | 0:46 | [Watch](https://youtu.be/uE2AcbExmZI) |
| 24 | [Masks: animate and follow](https://github.com/philrome/framewright/releases/download/tutorials/024_Masks_animate_follow.mp4) | Moving masks and mask transitions | 1:00 | [Watch](https://youtu.be/hNiP7yE-zOY) |
| 25 | [Hide faces automatically](https://github.com/philrome/framewright/releases/download/tutorials/025_Hide_faces.mp4) | Protect people in your video | 0:44 | [Watch](https://youtu.be/eHZwV-ujtn4) |

**Motion tracking**

| | Tutorial | What you learn | Length | YouTube |
|---|---|---|---|---|
| 26 | [Track a point or an object](https://github.com/philrome/framewright/releases/download/tutorials/026_Track_point_object.mp4) | Follow something that moves | 1:05 | [Watch](https://youtu.be/_SdqcGAyazA) |
| 27 | [Attach text, pictures and masks to movement](https://github.com/philrome/framewright/releases/download/tutorials/027_Attach_to_movement.mp4) | Make things stick | 0:49 | [Watch](https://youtu.be/PQboqVzixfE) |
| 28 | [Track a flat surface](https://github.com/philrome/framewright/releases/download/tutorials/028_Track_surface.mp4) | Replace a screen or sign | 0:42 | [Watch](https://youtu.be/u6Y9c8Z1Mfw) |

**Keyframes**

| | Tutorial | What you learn | Length | YouTube |
|---|---|---|---|---|
| 29 | [Keyframes: make anything move](https://github.com/philrome/framewright/releases/download/tutorials/029_Keyframes.mp4) | Animate values | 0:50 | [Watch](https://youtu.be/yQwyqydiun4) |
| 30 | [The keyframe editor and graph](https://github.com/philrome/framewright/releases/download/tutorials/030_Keyframe_graph.mp4) | Control the timing | 1:01 | [Watch](https://youtu.be/62jU6iw9uEg) |
| 31 | [Ready-made animations: arriving](https://github.com/philrome/framewright/releases/download/tutorials/031_Animations_arriving.mp4) | One-click entrances | 1:06 | [Watch](https://youtu.be/jVc1vfr577c) |
| 32 | [Ready-made animations: leaving](https://github.com/philrome/framewright/releases/download/tutorials/032_Animations_leaving.mp4) | One-click exits | 1:06 | [Watch](https://youtu.be/xrQDYtdluU4) |
| 33 | [Ready-made animations: the whole time](https://github.com/philrome/framewright/releases/download/tutorials/033_Animations_whole_time.mp4) | Constant movement | 1:08 | [Watch](https://youtu.be/FiHTGfLkN3A) |

**Effects and filters**

| | Tutorial | What you learn | Length | YouTube |
|---|---|---|---|---|
| 34 | [Using effects](https://github.com/philrome/framewright/releases/download/tutorials/034_Using_effects.mp4) | Add, order, animate and mask effects | 1:01 | [Watch](https://youtu.be/4D19mqFluyw) |
| 35 | [Effects: blur and sharpen](https://github.com/philrome/framewright/releases/download/tutorials/035_Effects_blur_and_sharpen.mp4) | Every blur and sharpen effect and its settings | 0:58 | [Watch](https://youtu.be/rz28KyMY8oQ) |
| 36 | [Effects: light](https://github.com/philrome/framewright/releases/download/tutorials/036_Effects_light.mp4) | Every light effect and its settings | 1:07 | [Watch](https://youtu.be/MQ2LlstWyKY) |
| 37 | [Effects: colour](https://github.com/philrome/framewright/releases/download/tutorials/037_Effects_colour.mp4) | Every colour effect and its settings | 1:03 | [Watch](https://youtu.be/9oLyVqTGSIU) |
| 38 | [Effects: distort](https://github.com/philrome/framewright/releases/download/tutorials/038_Effects_distort.mp4) | Every distort effect and its settings | 1:05 | [Watch](https://youtu.be/B3n4bcH-dQ8) |
| 39 | [Effects: style](https://github.com/philrome/framewright/releases/download/tutorials/039_Effects_style.mp4) | Every style effect and its settings | 0:40 | [Watch](https://youtu.be/-1czbvLJc9c) |
| 40 | [Effects: motion](https://github.com/philrome/framewright/releases/download/tutorials/040_Effects_motion.mp4) | Every motion effect and its settings | 0:47 | [Watch](https://youtu.be/DWq2ZvwvokY) |
| 41 | [Effects: split screen](https://github.com/philrome/framewright/releases/download/tutorials/041_Effects_split_screen.mp4) | Every split screen effect and its settings | 0:38 | [Watch](https://youtu.be/62G6y4CQMi4) |
| 42 | [Effects: art](https://github.com/philrome/framewright/releases/download/tutorials/042_Effects_art.mp4) | Every art effect and its settings | 0:34 | [Watch](https://youtu.be/cTo5vgA_PXo) |
| 43 | [Effects: retro](https://github.com/philrome/framewright/releases/download/tutorials/043_Effects_retro.mp4) | Every retro effect and its settings | 0:38 | [Watch](https://youtu.be/iAAEtfG6o4E) |
| 44 | [Effects: weather and particles](https://github.com/philrome/framewright/releases/download/tutorials/044_Effects_weather_and_particles.mp4) | Every weather and particles effect and its settings | 1:03 | [Watch](https://youtu.be/VQ0xSh8jRME) |
| 45 | [Effects: frames](https://github.com/philrome/framewright/releases/download/tutorials/045_Effects_frames.mp4) | Every frames effect and its settings | 0:39 | [Watch](https://youtu.be/mfXqa2bdblA) |
| 46 | [Filters: portrait and cinema](https://github.com/philrome/framewright/releases/download/tutorials/046_Filters_portrait_and_cinema.mp4) | Give footage a look | 0:49 | [Watch](https://youtu.be/NsNxBH4E3yY) |
| 47 | [Filters: film and retro](https://github.com/philrome/framewright/releases/download/tutorials/047_Filters_film_and_retro.mp4) | Give footage a look | 0:46 | [Watch](https://youtu.be/mDhBqAKglqc) |
| 48 | [Filters: landscape, food, night, black and white](https://github.com/philrome/framewright/releases/download/tutorials/048_Filters_landscape_food_night_black_and_white.mp4) | Give footage a look | 0:54 | [Watch](https://youtu.be/HsJYuKkrXV8) |

**Colour**

| | Tutorial | What you learn | Length | YouTube |
|---|---|---|---|---|
| 49 | [Correct light and colour](https://github.com/philrome/framewright/releases/download/tutorials/049_Correct_light_and_colour.mp4) | Fix a shot | 1:11 | [Watch](https://youtu.be/igwKg-GLCuk) |
| 50 | [Colour wheels and curves](https://github.com/philrome/framewright/releases/download/tutorials/050_Colour_wheels_and_curves.mp4) | Grade a shot | 0:54 | [Watch](https://youtu.be/OgqDHxfwIeQ) |
| 51 | [LUTs](https://github.com/philrome/framewright/releases/download/tutorials/051_LUTs.mp4) | Use ready-made looks | 0:31 | [Watch](https://youtu.be/ZY8AHcUnwps) |
| 52 | [Scopes](https://github.com/philrome/framewright/releases/download/tutorials/052_Scopes.mp4) | Judge colour by measuring | 0:51 | [Watch](https://youtu.be/8ktDDQyiZGk) |

**Audio**

| | Tutorial | What you learn | Length | YouTube |
|---|---|---|---|---|
| 53 | [Sound basics](https://github.com/philrome/framewright/releases/download/tutorials/053_Sound_basics.mp4) | Levels and fades | 1:02 | [Watch](https://youtu.be/SS5F5S2r0lE) |
| 54 | [The mixer](https://github.com/philrome/framewright/releases/download/tutorials/054_The_mixer.mp4) | Balance the tracks | 0:52 | [Watch](https://youtu.be/HfBBCJH4ybA) |
| 55 | [Music and sound effects online](https://github.com/philrome/framewright/releases/download/tutorials/055_Music_and_sound_effects_online.mp4) | Search, listen and download | 0:38 | [Watch](https://youtu.be/frpDYUV0fL4) |
| 56 | [Sound effects: tone, clean-up and loudness](https://github.com/philrome/framewright/releases/download/tutorials/056_Sound_effects_tone_cleanup_loudness.mp4) | Improve and change sound | 1:20 | [Watch](https://youtu.be/RPv4GC2AETA) |
| 57 | [Sound effects: space and voice](https://github.com/philrome/framewright/releases/download/tutorials/057_Sound_effects_space_and_voice.mp4) | Improve and change sound | 1:13 | [Watch](https://youtu.be/NKlqNn2J7uE) |
| 58 | [Voice changer](https://github.com/philrome/framewright/releases/download/tutorials/058_Voice_changer.mp4) | All voices | 1:19 | [Watch](https://youtu.be/3xJQux9CL5I) |
| 59 | [Turn music down under speech, and find beats](https://github.com/philrome/framewright/releases/download/tutorials/059_Duck_and_beats.mp4) | Automatic mixing and cutting to music | 0:43 | [Watch](https://youtu.be/PmUYzMT374Q) |
| 60 | [Record your voice and text to speech](https://github.com/philrome/framewright/releases/download/tutorials/060_Record_and_text_to_speech.mp4) | Add narration | 0:52 | [Watch](https://youtu.be/OxvZqFLVC-8) |

**Text and captions**

| | Tutorial | What you learn | Length | YouTube |
|---|---|---|---|---|
| 61 | [Text: add, type and style](https://github.com/philrome/framewright/releases/download/tutorials/061_Text_add_type_and_style.mp4) | Titles that look right | 1:16 | [Watch](https://youtu.be/_OyOeJvaoP0) |
| 62 | [Text styles, part 1](https://github.com/philrome/framewright/releases/download/tutorials/062_Text_styles_part_1.mp4) | Every ready-made style | 1:10 | [Watch](https://youtu.be/Kw81S7VFv5Q) |
| 63 | [Text styles, part 2](https://github.com/philrome/framewright/releases/download/tutorials/063_Text_styles_part_2.mp4) | Every ready-made style | 1:09 | [Watch](https://youtu.be/gVG1-sQcIfY) |
| 64 | [Text animation and spoken words](https://github.com/philrome/framewright/releases/download/tutorials/064_Text_animation_and_spoken_words.mp4) | Moving titles | 1:14 | [Watch](https://youtu.be/XxosB2_c5pw) |
| 65 | [Captions by themselves](https://github.com/philrome/framewright/releases/download/tutorials/065_Captions_by_themselves.mp4) | From speech to captions | 0:50 | [Watch](https://youtu.be/TOcGB2rNNcs) |
| 66 | [Subtitle files](https://github.com/philrome/framewright/releases/download/tutorials/066_Subtitle_files.mp4) | SRT in and out | 0:34 | [Watch](https://youtu.be/8ggXo4v1b2M) |
| 67 | [Moving stickers](https://github.com/philrome/framewright/releases/download/tutorials/067_Moving_stickers.mp4) | Subscribe buttons, hearts and more | 1:18 | [Watch](https://youtu.be/Ybpchkd0AYQ) |
| 68 | [Shapes and emoji](https://github.com/philrome/framewright/releases/download/tutorials/068_Shapes_and_emoji.mp4) | Arrows, bubbles and labels | 1:33 | [Watch](https://youtu.be/tl9bbu_nO3E) |

**Transitions**

| | Tutorial | What you learn | Length | YouTube |
|---|---|---|---|---|
| 69 | [Using transitions](https://github.com/philrome/framewright/releases/download/tutorials/069_Using_transitions.mp4) | Add, change and remove | 0:38 | [Watch](https://youtu.be/h3o6kd-jNGg) |
| 70 | [Transitions: dissolve](https://github.com/philrome/framewright/releases/download/tutorials/070_Transitions_dissolve.mp4) | Every one, with its settings | 0:42 | [Watch](https://youtu.be/tSH7kxKKO4k) |
| 71 | [Transitions: wipe, part 1](https://github.com/philrome/framewright/releases/download/tutorials/071_Transitions_wipe_part_1.mp4) | Every one, with its settings | 0:48 | [Watch](https://youtu.be/6ufXLANy064) |
| 72 | [Transitions: wipe, part 2](https://github.com/philrome/framewright/releases/download/tutorials/072_Transitions_wipe_part_2.mp4) | Every one, with its settings | 0:42 | [Watch](https://youtu.be/Vb_XSSca3Ho) |
| 73 | [Transitions: move, part 1](https://github.com/philrome/framewright/releases/download/tutorials/073_Transitions_move_part_1.mp4) | Every one, with its settings | 0:42 | [Watch](https://youtu.be/grDcsFGdvOI) |
| 74 | [Transitions: move, part 2](https://github.com/philrome/framewright/releases/download/tutorials/074_Transitions_move_part_2.mp4) | Every one, with its settings | 0:37 | [Watch](https://youtu.be/W_foKcChE-k) |
| 75 | [Transitions: style](https://github.com/philrome/framewright/releases/download/tutorials/075_Transitions_style.mp4) | Every one, with its settings | 0:50 | [Watch](https://youtu.be/PIq2TW0GzAg) |

**Chroma key and background**

| | Tutorial | What you learn | Length | YouTube |
|---|---|---|---|---|
| 76 | [Green screen](https://github.com/philrome/framewright/releases/download/tutorials/076_Green_screen.mp4) | Replace a coloured background | 0:49 | [Watch](https://youtu.be/oOCCWhnGMKM) |
| 77 | [Remove a background without a green screen](https://github.com/philrome/framewright/releases/download/tutorials/077_Remove_background.mp4) | Keep only the people | 0:35 | [Watch](https://youtu.be/URJk0Fg2nmc) |

**Export**

| | Tutorial | What you learn | Length | YouTube |
|---|---|---|---|---|
| 78 | [Export a video](https://github.com/philrome/framewright/releases/download/tutorials/078_Export_a_video.mp4) | The right settings for every platform | 0:52 | [Watch](https://youtu.be/TiPg-ZpBjkI) |
| 79 | [Export sound, and queue exports](https://github.com/philrome/framewright/releases/download/tutorials/079_Export_sound_and_queue.mp4) | Sound files and several exports | 0:35 | [Watch](https://youtu.be/12pkrE0OzXI) |

**More tools**

| | Tutorial | What you learn | Length | YouTube |
|---|---|---|---|---|
| 80 | [Every shortcut and mouse gesture](https://github.com/philrome/framewright/releases/download/tutorials/080_Shortcuts_and_gestures.mp4) | Work faster | 0:47 | [Watch](https://youtu.be/R6tJAJVbbvI) |
| 81 | [Solving problems](https://github.com/philrome/framewright/releases/download/tutorials/081_Solving_problems.mp4) | Messages and what to do | 0:45 | [Watch](https://youtu.be/gE3hTrxoDs8) |

</details>

The footage and music in them belong to others, who are named in [Credits.md](https://github.com/philrome/framewright/releases/download/tutorials/Credits.md).
Pass it on together with the videos.

## Update and remove

**Update:** install the newer version the same way. It replaces the old one and keeps your settings and projects.

**Remove:**

| | How | Settings, which you can delete yourself |
|---|---|---|
| Windows | **Settings > Apps > Framewright > Uninstall** | `%LOCALAPPDATA%\Framewright` |
| Mac | Drag Framewright from Applications to the Bin | `~/Library/Application Support/Framewright` |
| Ubuntu, Mint, Debian | `sudo apt remove framewright` | `~/.local/share/Framewright` |
| Other Linux | Run `install.sh --remove` from the unpacked folder | `~/.local/share/Framewright` |

Your projects and videos stay where they are.

## Problems

| What you see | What to do |
|---|---|
| Windows or macOS warns about the app | See [Install](#install). The app is not signed, which costs money every year |
| Playback stutters | Choose **Half** or **Quarter** below the picture, or **Playback > Make proxies for large footage** |
| The picture is wrong or black with large footage | Switch off **Playback > Decode with the graphics card** |
| "Preview unavailable" | Update the driver of your graphics card |
| The app closed by itself | Start it again. It offers to restore your work |
| Something else | Tell us under [Issues](https://github.com/philrome/framewright/issues), with your system and what you did. The file `log.txt` in the settings folder helps, but it has names of your files in it, so read it before you share it |

**What was tested:** Windows 10 on one computer with an AMD graphics card, Ubuntu 24.04 without a graphics card, and macOS 15 on a Mac at GitHub. Other systems
should work, but nobody has tried them yet. This is version 0.16, so save often and keep your original files.

## Privacy

Everything happens on your computer. The app goes online only when you open **Audio** or **Stock** in the Library, and once to download the speech model for captions.
Your projects and videos are never sent anywhere. More is in the [guide](framewright/guide.md#privacy).

## For developers

<details>
<summary><b>Run from source, test, build and release</b></summary>

Python 3.12 is needed, and `ffmpeg` on the PATH for the tests only. [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) explains how the app is made, and what was and was not tested.

**Set up and run on Windows**

    py -3.12 -m venv .venv
    .venv\Scripts\python.exe -m pip install -r requirements.txt
    .venv\Scripts\python.exe -m pip install --no-deps faster-whisper==1.2.1
    .venv\Scripts\python.exe installer\ffmpeg.py
    .venv\Scripts\python.exe -m framewright [project.fwproj]

The fourth line replaces the FFmpeg that comes with PyAV by one without GPL parts. After that, `Framewright.cmd` starts the app too. On Linux the paths are
`.venv/bin/python` and `installer/ffmpeg.py`, which needs `patchelf`. On a Mac, `installer/mac.sh` does all of it.

**Test**

    .venv\Scripts\python.exe -m pytest

The tests make their own media. Windows open briefly while they run.

**Build the packages**

    .venv\Scripts\python.exe installer\build.py

It writes `dist/Framewright-<version>-win64.msi`. For Linux, see the first lines of `installer/linux/Dockerfile`. For Macs, update the branch `mac` on GitHub:
`.github/workflows/mac.yml` then builds and tests the `.dmg` there. Raise `VERSION` in `framewright/__init__.py` first, so that it replaces the installed version.

**Release**

Write what is new in `docs/RELEASE.md`, then push a tag with the version, such as `v0.16.1`. `.github/workflows/release.yml` builds and starts the packages for
Windows, Mac and Linux and the container, and publishes them once all of them work. Its report is in the branch `release-result`.

</details>

## Licence

Framewright is free for everyone to use, share and change, under the [MIT licence](LICENSE). The videos you make are yours. The parts made by others keep their own
licences, which are in the folder `licences` of the installed app and described in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

The screenshot shows parts of "Aerial views of a car driving in snow through a forest" by Vladislav Sanikovich and "Drone Flight- Cape Kiwanda, Pacific City, Oregon"
by Aerial Northwest, both [CC BY 3.0](https://creativecommons.org/licenses/by/3.0), changed.
