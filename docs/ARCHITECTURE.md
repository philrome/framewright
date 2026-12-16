# Framewright: architecture and roadmap

"Framewright" is a working title; it is defined once, in `framewright/__init__.py`.

## 1. Stack

| Concern | Choice | Why |
|---|---|---|
| Desktop UI | Qt 6 (PySide6) | Dockable, resizable panels, mature text and input handling, on Windows, macOS and Linux |
| Decode / encode | FFmpeg libraries through PyAV | In-process, exact timestamps, hardware encoders, no command-line piping |
| Compositing, effects, masks | OpenGL 3.3 shaders through ModernGL | Runs on NVIDIA, AMD and Intel; one renderer serves both preview and export |
| Audio | PortAudio (sounddevice) + NumPy | The sound card is the playback master clock |
| Tracking | OpenCV | Optical flow, feature matching and homography |
| Orchestration | Python 3.12 | Pixel and sample work runs in native code that releases the interpreter lock |

### Alternatives considered

- **C++ / Qt / FFmpeg.** Highest performance ceiling, much slower to build and change. VS 2019 C++ tools
  are installed on the development machine, so an individual hot path can become a native extension if
  profiling shows the need.
- **Tauri or Electron with WebCodecs/WebGPU.** Good UI tooling, but codec coverage depends on the browser
  engine, and frame-accurate access to professional formats would need a second native engine anyway.

### Measured before choosing (Ryzen 7 5700X, Radeon RX 9060 XT)

| Test | Result |
|---|---|
| Software decode, 1080p / 4K H.264 | 1320 / 310 fps |
| D3D11 hardware decode including copy back, 1080p / 4K | 613 / 186 fps |
| 5 layers: upload + 17-tap blur + mask + readback, 1080p / 4K | 154 / 40 fps |
| AMF encode at 1080p, H.264 / HEVC / AV1 | 138 / 162 / 162 fps |

Synthetic footage, so real camera files will be slower. Software decode won here because hardware frames
had to be copied back to system memory. Phase 5 measured again with heavier 4K footage, where the graphics card wins
(section 9), so it is used from 2560 x 1440 up.

## 2. Modules

```
framewright/
  core/       project model, animation, timeline edits, undo, save/load, recovery, SRT, time arithmetic   (no UI, no codecs)
  media/      probing, frame-accurate video and audio readers, the picture memory, proxies, HDR conversion, thumbnails,
              waveforms, tracking, watching (shaking, scenes, what to look at), pictures between frames, voices of the system, and listening (speech,
              beats, transcription)
  playback/   audio output and master clock, player, recording, and listening to a sound while it arrives from
              the internet
  render/     scene reader (which frames and sounds are due), effects and transitions, text, stickers, colour curves and LUTs,
              sound effects and voices, layout, reframing, and GPU renderer, shared by preview and export
  ui/         windows and panels
  export/     encoder and render queue
  system.py   everything that differs between Windows, macOS and Linux
  fonts/      stand-ins for the fonts of Windows on the other systems
  guide.md    the user guide, shown under Help
installer/    build.py makes the .msi, .dmg, .deb and .tar.gz with cx_Freeze, plus the licence texts that go into them
tests/
```

`core` imports nothing from the other packages. `ui` is the only package that may import all of them.
Folders for later phases are created when they have content.

### Rules that keep it correct

- **Time** is an integer frame number plus an exact rational rate (30000/1001, never 29.97).
- **One renderer.** Export calls the same code as preview, so what you see is what you render.
- **Audio is the clock.** Video frames are chosen to match the audio position. If decoding falls behind,
  frames are skipped rather than drifting out of sync.
- **Edits are pure functions.** Tracks and clips are immutable; an edit returns new tracks. Undo keeps the old ones,
  and playback and export can read their version safely while the user carries on.
- **Source files are opened read-only.** Projects store references only.
- **The UI thread never decodes.** Workers hand it finished pictures.

### Speed and memory

- **Proxies** (`media/proxies.py`) keep the times of the original's frames, so every position shows the same frame at any
  project rate. All their frames are keyframes. They are found by the original's path, size and date, like thumbnails.
  `Scene.proxies` is filled by the viewer only, so an export cannot use them. A damaged one is replaced by the original.
- **Picture memory** (`media/framecache.py`): one for the preview, a sixteenth of the computer's memory, from 256 MB to 2 GB.
  The oldest pictures go first. Export and tracking do not use it.
- **Decoding on the graphics card** (D3D11) starts at 2560 x 1440 and falls back to the processor when it cannot open or
  fails later. It uses 4 threads, which are as fast as 16 and take about 40% less memory.
- **Open files**: idle ones are closed early when those open add up to more than four 4K pictures.
- **Export** decodes on its own thread while other pictures are drawn and encoded.
- **10-bit and HDR**: 10 and 12-bit footage goes to the GPU as it is. PQ and HLG are converted in the shader that draws the
  clip, before effects, with plain white at 203 nits and a soft shoulder up to 1000. `media/hdr.py` has the same sums for
  thumbnails, and a test keeps the two equal.

### How a clip is drawn

1. The source frame, chosen from the clip's speed.
2. Effects, in their listed order. Each may be limited by masks that target it.
3. Crop and the masks that cut out the clip.
4. Effects that reach outside the cut-out: glow and drop shadow.
5. Position, scale, rotation, opacity and blend mode.

A transition draws its two sides on separate canvases and mixes them, then joins the layers below.
`render/layout.py` holds the geometry, and both the renderer and the handles in the preview use it, so they always agree.
To add an effect, filter or transition, add one entry to `render/more_effects.py`, `filters.py` or `more_transitions.py`: its tile and
settings appear in the app by themselves. `render/motions.py` has the clip animations, made of transitions and effects. Sound
effects work the same way in `render/sound.py`, and text styles in
`render/text_styles.py`.

### Clips without a file

A clip's `role` says what it shows: `text`, `solid`, `adjust` (changes everything below it) or `sequence`. A sequence is a
compound clip. Its tracks are stored in the project, and it is read as a scene of its own, so it can hold anything,
including other sequences, but never itself. The project's `tracks` are always those of the sequence that is open.

### Tracking

A tracker belongs to a clip and stores four corners per frame, as keys in fractions of the picture. Frames where the
subject was not found have no key. Text, clips and masks store a `follow`: the tracker, and where its corners were when
they were attached. The movement since then is applied after the clip's own position, so both can be changed separately.

`Follower` in `media/tracking.py` follows details and is finer than a pixel, but expects something that keeps its shape. For objects, `Recogniser` helps
when it gets lost: a small model (VitTrack) that knows a walking animal or a car in the next shot again. Its box trembles, and it takes similar things
for each other, so it only decides when `Follower` cannot, and has to be surer when the size changes suddenly. On a walking horse that raised the share
of frames from 36 to 79 %, until another horse hid it, and on a car across two cuts from 38 to 94 %.

### Sounds, photos and videos from the internet

`media/online.py` searches [Openverse](https://api.openverse.org/) without an account, which allows about 100 searches a minute and
1000 a day from one address. It asks only for CC0, public domain and CC BY, because the other licences forbid paid use or changes.
Downloads go over https only, also after a redirect, are limited to 300 MB and get a cleaned file name. A sound's credit is kept in
the project. Openverse does not guarantee that a licence stated by a website is right, and the guide says so.

Photos use two sources. Openverse is asked for the WordPress photo directory only (CC0, 2048 pixels): of the others, StockSnap and Rawpixel come as
copies of about 1000 pixels, and previews of Wikimedia pictures failed every time. Wikimedia Commons is asked directly for other photos and for
videos. Its answers are kept only if their licence reads CC0, public domain or CC BY, so not the share-alike ones. Of large videos the 1080p copy
is used. Its search is often "too busy" for some seconds, so it is asked twice before saying so.

### Blend modes

Darken, multiply and the like that the graphics card can blend by itself are drawn straight away. For the others, and for adjustment layers, the frame is
built up in a texture that the shader can read.

### Another shape

`render/reframe.py` changes every clip in one edit. A clip that fills the frame is scaled to fill the new one, and its position is worked out again
so the same spot stays in the middle. Other clips keep their size and relative place. `media/watch.py` finds the subject six times a second. Faces count most, the larger the more; they are
found at 640 pixels with YuNet. Then comes what moves otherwise than the camera and what differs in colour, at 192 pixels. The calmest path through those is found with dynamic programming, shot by shot, and stored as a few ordinary
keyframes, so it can be edited. Judging colour by the direct surroundings was tried on real footage and was worse.

A clip with a **blurred background** (`backed` in `render/scene.py`) becomes a small frame of its own: an enlarged, blurred copy with the clip over it.
The rest treats that as one picture, so fades, transitions and blend modes need nothing extra. The copy shares colour effects and filters only.

### Hiding faces

`media/faces.py` looks for faces 15 times a second in a picture 1280 pixels wide, links them from one moment to the next within a shot, and makes an ordinary
blur or mosaic with one animated mask for each. Preview, export, undo and editing by hand need nothing new. A face has to be clear once, and is then followed
while it is less clear. It stays hidden for 0.3 seconds before and after. On six real videos, 1239 of the 1243 faces that the same finder sees clearly in
frames it had not used were covered. That says nothing about faces it never sees. A crowd is slow: 68 faces took 37 ms a frame to draw.

### Removing the background

`media/cutout.py` runs MODNet on each picture as it is read, so there are no extra files and preview and export give the same result. It looks at the
picture at 512 pixels on the shorter side. The answer travels with the picture as `Picture.matte`, and the shader that draws the picture multiplies by it.
ONNX Runtime uses the graphics card through DirectML, and the processor if that fails. Separate spots smaller than 8% of the largest person are dropped.
On an AMD RX 9060 XT reading an HD frame takes 30 ms with it. On real footage an interview came out clean, hair included. A crowd, distant
groups and people seen from behind did not.

### Captions

`media/speech.py` downloads a fixed version of a model and checks its SHA-256 before it is used. `media/listen.py` runs it with faster-whisper on the
processor, because its engine has no support for AMD cards. Quiet parts are skipped, because the model invents words in silence.

### Stickers

Shapes are SVG made for this app, in `render/stickers.py`. A moving one is a function that gives the SVG at a moment, so it stays sharp at any size and
frame rate. Emoji are drawn with the font Segoe UI Emoji that Windows has. It is not shipped. Microsoft's
terms for using its emoji in sold videos have not been checked.

### Stabilising

`media/watch.py` measures how the camera moves from frame to frame and stores the path in the clip, counted in frames of the media. So it
still fits after cutting, reversing or slowing down. `core/steady.py` evens that path out when a picture is drawn. The difference, and one
zoom for the whole clip that hides the edges, go into `layout.straightened`, so crop, masks, tracking and handles all agree with it.

### Smooth slow motion

`SceneVideo` reads such clips at the file's own frame rate. If no frame falls on the moment, `media/between.py` makes one from its two
neighbours with OpenCV's DIS optical flow, on the processor. At a cut it shows the nearer one.

### Settings and keyframes

A setting is a number, a tuple of numbers (a colour or mask shape), or a tuple of keys. Keys count frames from the start
of their clip and carry a CSS-style Bezier curve to the next key. Clips store only the settings that were changed. Speed is
a setting too: negative plays backwards and 0 holds the picture.

### Project file (`.fwproj`)

UTF-8 JSON with a `version`. Older versions are upgraded step by step on load; newer versions are refused
rather than partly read. Saving writes a temporary file and swaps it in, keeping the previous save as
`.bak`. If a project cannot be read, the app offers to open that one. Media is stored with both absolute and project-relative paths, so moving a whole folder still works.

Unsaved work is written to `%LOCALAPPDATA%\Framewright\recovery` every 20 seconds and offered on the next
start if the app did not close normally.

## 3. Risks and limits

| Risk | Handling |
|---|---|
| Python's interpreter lock could cause stutter with many layers | Heavy work is native. Phase 5 found the limits in decoding and copying, not in Python, so nothing was moved to C++ |
| Long-GOP footage is slow to step backwards | Proxies, the picture memory, and decoding many frames at once when going backwards |
| HDR (PQ/HLG) footage | Converted to standard colour. HDR export would need 10-bit encoding and a wide-gamut pipeline, and is not planned |
| Bands after strong grading | 10-bit sources are read and graded at full depth. The finished picture and the exported file have 8 bits, without dithering |
| AI features need external models | Transcription is an optional install. A small face finder is included. Background removal and vocal separation are not |
| Parity with Premiere or VEGAS is many person-years of work | Each phase ships something usable, and gaps are documented |

### Licences

| Dependency | Licence | Effect on distribution |
|---|---|---|
| Qt / PySide6 | LGPL v3 | Ship as separate DLLs and include the notices |
| PyAV | BSD | None |
| FFmpeg 9.1 from the FFmpeg-Builds project (LGPL variant, commit 6a99270c64), put in place of PyAV's own by `installer/ffmpeg.py` | LGPL v3, with libraries under LGPL, BSD, MIT and similar licences | Ship as separate DLLs, include the notices and say where the source is. PyAV's own copy has x264 and x265 (GPL) and must not be shipped: `installer/build.py` stops if it finds it |
| ModernGL, NumPy, sounddevice/PortAudio | MIT / BSD / MIT | Include the notices |
| OpenCV (headless) | Apache 2.0, with third-party parts listed in its `LICENSE-3RD-PARTY.txt` | Include both notices |
| Python, cx_Freeze (its starter is in the installer) | PSF | Include the notices |
| Microsoft Visual C++ runtime | Microsoft's redistributable terms | Included by cx_Freeze with its licence |
| winrt (pywinrt), for the voices of Windows | MIT | Include the notices. Microsoft's terms for using the voices in sold videos have not been checked |
| YuNet face finder, `framewright/media/faces.onnx` (`face_detection_yunet_2026may.onnx` from OpenCV Zoo, 230 KB; OpenCV 5 needs this one, not the 2023 file) | MIT | Include the notice, in `installer/licences` |
| VitTrack object tracker, `framewright/media/objects.onnx` (`object_tracking_vittrack_2023sep.onnx` from OpenCV Zoo, 715 KB) | Apache 2.0 | Include the notice |
| MODNet people finder, `framewright/media/people.onnx` (26 MB, Xenova's conversion) | Apache 2.0 | Include the notice |
| faster-whisper, tokenizers, huggingface_hub, tqdm, Silero speech finder | MIT, Apache 2.0, MPL 2.0 | Include the notices |
| CTranslate2 | MIT, **but contains Intel MKL and comes with Intel OpenMP, which are not open source** | Allowed to be passed on, with their terms. Its NVIDIA file is left out |
| ONNX Runtime with DirectML | MIT, **but DirectML has Microsoft's own terms** | The same |
| Fonts in `framewright/fonts`, for macOS and Linux | SIL Open Font License 1.1 | Include `OFL.txt`. Left out of the Windows package |
| PortAudio, libxcb and libxkbcommon, in the Linux packages | MIT | Include the notices |
| FFmpeg 9.1 for Macs, built by `installer/mac.sh` | LGPL, with the same kinds of libraries | As above. PyAV is compiled against it |
| espeak-ng, the voices on Linux | GPL v3 | **Not shipped.** The app starts the program if the user has installed it |
| Whisper speech models, downloaded by the user | MIT | Not in the installer |

H.264, HEVC and AAC may also carry patent licensing obligations for commercial distribution in some
countries. That needs legal advice, not an engineering decision.

**From 0.16 the installer may be shared.** It has no GPL parts. The app is free for everyone under the MIT licence (`LICENSE`). Intel MKL, Intel OpenMP and DirectML
may be passed on as part of an app, unchanged and with their terms, but are not open source. **Do not share 0.15 or older**: those installers contain x264 and
x265. This is an engineer's reading of the licences, not legal advice.

Software encoders are now OpenH264 (BSD), Kvazaar (BSD) and SVT-AV1 (BSD). Kvazaar only takes sizes that are multiples of 8, so the rest is added while encoding and
marked as cropped. Cisco pays the H.264 patent fees only for the OpenH264 files it builds itself, which this is not.

## 4. Roadmap

| Phase | Delivers | Finished when |
|---|---|---|
| **1 Foundation** | App shell, projects, saving and recovery, import, preview | Acceptance tests below pass |
| **2 Core editing** | Multi-track timeline, split/trim/move/ripple, snapping, linked audio, undo, audio mix, media folders, MP4/MOV export | A multi-track edit exports with correct length, size and sync |
| **3 Pro tools** | Keyframes and graph editor, transforms and crop, speed, reverse and freeze, sound-only export, Bezier pen masks (feather, expansion, invert, add/subtract/intersect, animated points), chroma key, effects, transitions | Acceptance criteria 5 to 8 of the brief |
| **4 Advanced** | Nested sequences, Point/object/planar tracking, mask tracking, grading and scopes, LUTs, audio effects, text, SRT, captions | Criterion 9 of the brief |
| **5 Performance** | Proxies, frame cache, GPU decode, profiling | Agreed playback targets on real 4K projects |
| **6 Release** | Installer, recovery and export validation, user guide | Clean install and full edit on another PC |

### After phase 6

| Round | Delivers |
|---|---|
| **0.10** | Crop window with straighten, 97 effects, 43 filters, 59 transitions, more text styles, clip animations, speed curves, online music and sound effects |
| **0.11** | Stabilising, splitting into scenes, smooth slow motion, voice recording, text to speech |
| **0.12** | Stickers, 21 blend modes, stock photos and videos, reframing for other shapes, 18 changed voices |
| **0.12.1** | Faces come first when the shape changes |
| **0.13** | Blurred background instead of bars, 40 moving stickers |
| **0.14** | Faces found and hidden |
| **0.15** | Background removal and captions in the installed app |
| **0.16** | No GPL parts, so the app can be shared |
| **Needs AI models** | Vocal separation, background removal for animals and things. Their size and licences have to be agreed first |

## 5. Milestone 1 acceptance tests

1. Create a project, choosing size and frame rate; save it; reopen it with identical contents.
2. Import real video, audio and image files; unreadable files are reported, not silently skipped.
3. Seeking to frame N shows exactly frame N, including 29.97 fps and long-GOP files.
4. Playback keeps audio and video together.
5. Colours are correct for BT.601, BT.709, limited-range and full-range sources.
6. Rotated phone footage and non-square pixels display correctly.
7. Missing media can be relinked; other missing files in the same folder are found with it.
8. After a forced kill, unsaved work is offered for recovery.
9. A damaged or newer-version project gives a clear error and is not modified.

### Milestone 1 results (Ryzen 7 5700X, Radeon RX 9060 XT)

All nine pass. 1 to 7 and 9 are automated in `tests/`. 8 was checked by killing the real app and restoring.
Pictures shown per second in the running app, counting start-up delay: 28.4 at 1080p29.97, 56.9 at 1080x1920p60,
28.3 at 4Kp30. With no graphics card (Mesa software rendering), 28.9 at 1080p29.97. All synthetic footage.

## 6. Milestone 2 acceptance tests

1. Split, move, trim, ripple, copy and delete give exact frame positions, with linked sound following.
2. Any sequence of edits can be undone and redone to identical projects.
3. An exported edit has the right length, the right source frame at every position, and sound on time.
4. Preview and export use the same renderer, and exported colours match the source.
5. A cancelled or failed export leaves no partial file and does not damage an earlier one.
6. Editing during playback and during an export is safe; the export keeps the version it was given.
7. A timeline of thousands of clips stays responsive.

### Milestone 2 results (Ryzen 7 5700X, Radeon RX 9060 XT)

All seven pass and are automated in `tests/`, except that "every frame" is checked on short numbered test clips.
Exports were checked in H.264, H.265 and AV1, in software and on the AMD encoder.

| Measurement | Result |
|---|---|
| Playback, 1080x1920p60 over 1080p29.97, with two sound tracks | 28.4 pictures/s of 30, counting start-up |
| Export at 1080p, graphics card / software H.264 | 70 / 34 fps |
| Export at 4K, graphics card / software H.264 | 32 / 12 fps |
| Redraw a timeline of 20,000 clips, zoomed in / all showing | 23 / 33 ms |

NVIDIA and Intel encoders are supported in code but have not been run. All footage was synthetic.

## 7. Milestone 3 acceptance tests

1. Position, scale, rotation, anchor and crop put pixels exactly where the numbers say, with and without effects.
2. Masks drawn with the pen can be edited point by point, combined, feathered, expanded, inverted and animated.
3. A mask can limit one effect, and nothing outside it changes.
4. Every effect and transition runs. Transitions start on the first clip and end on the second.
5. Speed, reverse, freeze and ramps show the expected source frame, and sound stays in time with them.
6. Keys can be added, moved together, copied, pasted, deleted and eased in the graph.
7. The chroma key removes an uneven green screen and leaves other colours alone.
8. All of it survives saving, undo and export.

### Milestone 3 results (Ryzen 7 5700X, Radeon RX 9060 XT)

All eight pass and are automated in `tests/`, on synthetic media.

| Measurement | Result |
|---|---|
| Playback of two layers with 4 effects and 2 masks, 1080p | 28.9 pictures/s of 30, counting start-up |
| Export of that edit at 1080p, graphics card | 88 fps |
| One step of dragging a setting, with 4 effects on the clip | 27 ms |

Not run: real camera footage, NVIDIA and Intel graphics. Nobody has listened to the sound; its timing and levels were
measured.

## 8. Milestone 4 acceptance tests

1. Text is placed, wrapped, styled and animated as set, can be typed in the preview, and looks the same at every size.
2. SRT files can be imported, restyled together, and exported with the same times and words.
3. Objects, points and flat surfaces are followed in both directions. A hidden subject is found again when it returns.
4. A track can be corrected and continued. Text, clips and masks stay on what they follow.
5. Grading, curves, wheels and LUTs give the expected values, and the scopes agree with the picture.
6. Sound effects give the same result wherever playback starts, and change what they should.
7. Adjustment layers change only what is below them. A compound clip looks and sounds like its contents.
8. All of it survives saving, undo and export.

### Milestone 4 results (Ryzen 7 5700X, Radeon RX 9060 XT)

All eight pass and are automated in `tests/`, on synthetic media.

| Measurement | Result |
|---|---|
| Playback of a compound clip with tracked text and captions under an adjustment layer, 1080p | 29.1 pictures/s of 30, counting start-up |
| Playback of a title over a clip with colour wheels and curves, 1080p | 29.0 pictures/s of 30 |
| Export of that 30-second edit at 1080p, graphics card | 11 s |
| Tracking an object through 180 frames at 720p | under 10 s |
| Tracking error on test footage, object and surface / point | under 2.5 / 2 pixels |
| All eight sound effects at once, per 50 ms of sound | 12 ms, and 430 ms for the very first block |

Not run: real camera footage, a real speech model, NVIDIA and Intel graphics. Nobody has listened to the sound.

## 9. Milestone 5 acceptance tests

1. A proxy shows the same frame as its original at every position, including files with uneven frame times, and upright.
2. Proxies can be made, cancelled, switched off and deleted. Exports never use them.
3. Damaged, deleted and out-of-date proxies do no harm.
4. Decoding on the graphics card gives the same pictures, and a fault moves the work to the processor.
5. Pictures are kept within a fixed amount of memory, and a changed file is never confused with its older version.
6. 10-bit footage keeps its colours, and PQ and HLG footage is converted as calculated.
7. Three layers of 4K play at full speed with proxies.

### Milestone 5 results (Ryzen 7 5700X, Radeon RX 9060 XT)

All seven pass. 1 to 6 are automated in `tests/`, and 7 was measured in the app. The footage was synthetic with added noise:
4K30 H.264 at 100 Mbit/s, 4K60 H.265 and 4K30 10-bit HLG H.265, in a 1080p project at 30 frames per second. "Before" is Phase 4.

| In the app | Before | Originals | Proxies |
|---|---|---|---|
| Three 4K layers, pictures/s of 30 | 11.8 | 22 to 24 | 29.5 |
| A cut every second between four 4K files | 27.7 | 29.4 | 29.4 |
| Jump in the 4K60 file, median of frames not in memory / with proxy | 408 ms | 122 ms | 7 ms |
| Step back in the 4K60 file, slowest | 937 ms | 41 ms, after playing it | 36 ms |
| Memory after all tests | 3.7 GB | 5.7 GB | 2.1 GB |

| Elsewhere | Before | Now |
|---|---|---|
| Decoding 4K60 H.265 | 84 fps | 264 fps |
| Export of one 4K layer at 1080p / 4K | 62 / 39 fps | 64 / 45 fps |
| Export of three 4K layers at 1080p / 4K | 23 / 19 fps | 27 / 23 fps |
| Making proxies for 48 seconds of 4K | | 11 s, 82 MB |

Without proxies, memory stayed between 4.7 and 6.0 GB during 80 seconds of playing and jumping through two layers of 4K.
Export of several 4K layers is now limited by the card's video engine, which decodes and encodes at the same time.

Not run: real camera or HDR footage, NVIDIA and Intel graphics, computers with little memory or no graphics card.

## 10. Milestone 6 acceptance tests

1. Files as they come from cameras, phones, the web and old devices either work or are refused with a clear reason.
2. Long random editing never breaks a project: undo, saving and export always match it.
3. Every codec gives a valid file with the right length, colour tags and sound in step.
4. After the app is killed while it plays and exports, the work comes back unchanged.
5. A damaged project opens from its backup.
6. The installer works for a normal user. The installed app edits and exports without Python or FFmpeg on the PATH.
   Uninstalling leaves only settings.
7. Clean install and full edit on another PC.

### Milestone 6 results (Ryzen 7 5700X, Radeon RX 9060 XT, Windows 10)

1 to 6 pass. **7 has not been done: there was no second PC.** 5 is automated in `tests/`. The others were run with scripts.

| Test | Result |
|---|---|
| About 37 kinds of generated files: interlaced, variable rate, 240 and 1 fps, ProRes, DNxHR, VP9 with transparency, 8K, 5.1 sound, damaged and empty files | All play, seek and export at the right length, or give a clear message |
| 7 random editing runs of 400 to 500 steps, the longest export 60,019 frames | No crashes and no differences. The slowest step took 0.9 s |
| H.264, H.265 and AV1, on the card and on the processor | All valid, sound and picture equally long. Similarity to a deliberately hard source (SSIM) 0.85 to 0.87, like FFmpeg itself at that size |
| AMD encoders in their quality mode | SSIM 0.003 to 0.007 better, still 43 to 44 fps at 4K |
| App killed while playing and exporting | Restored project identical, export works again |
| Installer, 110 MB (290 MB installed) | Installed silently and through its screens, replaced an installed copy, removed cleanly |
| Installed app | Opened a project by its file, played, split and exported 719 frames. It also starts with software drawing only |

**Found on the way:** the first installer left out empty folders, and the installed app could not start. `build.py` now puts a
file in each. The first check had only run the built folder, so always test the installed copy.

Not run: another PC, Windows 11, NVIDIA and Intel graphics, real camera footage, a real speech model.
