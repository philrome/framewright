# Framewright guide

Framewright is a video editor for Windows 10 and 11, Macs with an Apple chip, and Linux. It never changes your own files: a project only remembers what you did
with them.

## Install and remove

**Windows:** open the `.msi` file. It installs for you alone, so it needs no administrator. It is not signed by a known publisher, so
Windows may warn about it: choose **More info**, then **Run anyway**. A newer version replaces an older one and keeps
your settings. Remove the app in **Settings > Apps**. Projects and videos stay where they are. Settings, logs, thumbnails
and proxies stay in `%LOCALAPPDATA%\Framewright`, and you can delete that folder yourself.

**Mac** (Apple chip, macOS 15 or newer): open the `.dmg` file and drag Framewright to Applications. It is not signed by a developer known to Apple, so
macOS refuses it the first time: open it once, then choose **System Settings > Privacy & Security > Open Anyway**. Settings are in
`~/Library/Application Support/Framewright`.

**Linux** (64-bit, as new as Ubuntu 24.04, Debian 13 or Fedora 40): open the `.deb` file on Ubuntu, Mint and Debian. Elsewhere, unpack the `.tar.gz`
file and run `install.sh` in it. `install.sh --remove` removes it again. Settings are in `~/.local/share/Framewright`.

In this guide, Ctrl is ⌘ on a Mac.

## A first edit

1. **Library**, on the left: import media, then double-click it to put it on the timeline.
2. Click a clip. Handles appear on it in the preview, and its settings in **Details**, on the right.
3. Drag a tile from **Effects**, **Transitions**, **Filters** or **Animations** onto a clip, or select the clip and double-click the tile.
4. **Pen mask**, above the preview: click for corners, drag for curves, click the first point to finish. The mask cuts
   out the clip. To blur a face instead, add a blur, then set the mask to "Limits Gaussian blur".
5. Click the diamond beside any setting to animate it, move the playhead, and change the setting. The **Keyframes** tab
   shows the curve.
6. **Export**, top right.

## Music and sound effects

Open **Audio** in the Library. Choose **Music** or **Sound effects**, then search or pick a word under **Browse**. Search in
English: most titles are.

- The play button lets you listen first. Nothing is saved while you listen.
- **+** downloads the sound to `Music\Framewright`, adds it to your project and puts it at the playhead.
- **My audio** shows the sounds already in the project. To use your own file, import it like a video.
- Everything shown may be used in any video, also a paid one. Some makers ask to be named: press **Copy credits** and paste the
  text where you publish. Point at the line under a title to see its terms.
- The licence is what the website it comes from states. Keep the credits, in case a video platform asks about a song.

## Stock photos and videos

Open **Stock** in the Library, choose **Photos**, **More photos** or **Videos**, and search in English. Double-click a picture to download it to
`Videos\Framewright` and add it at the playhead, above what is there.

- **Photos** come from the WordPress photo directory, **More photos** and **Videos** from Wikimedia Commons. Wikimedia is a collection of
  knowledge more than a stock library, so try several words. It is also busy at times: then wait a moment and press **Try again**.
- All of it may be used in any video, also a paid one. Some makers ask to be named: press **Copy credits**, as for music.
- The licence covers the picture, not what is in it. For people who can be recognised, brands and works of art in an advertisement, you may
  need their permission as well.

## Stickers

**Stickers** in the Library has 40 moving stickers, such as a Subscribe button that is clicked, hearts and a countdown, and also arrows, speech bubbles, labels and emoji. Double-click one to add it at the playhead, then move and turn it in the
preview. Arrows, bubbles and labels can have another colour in Details. Add a movement from **Animations**, or let a sticker follow something with
**Track**. A transparent image of your own works the same way.

Point at a moving sticker in the Library to see it move. Those that draw something, such as the tick and the circle, do it once and then stay. The
others go on for as long as the clip is.

## Vertical, square or wide

Press the shape below the preview, such as **16:9**, or **File > Change shape**. The whole project gets the new shape in one step, and one
undo brings the old one back.

- **Follow faces and movement** looks at each video and moves the frame along. Faces come first, then what moves or stands out. Without a face it
  can miss when there are several subjects, or when the camera itself moves a lot. Look through the result, and correct it with Position in
  Details. Faces are found on your computer. The app does not know who they are, and keeps nothing about them.
- **Keep the middle** cuts off both sides. **Show everything, with bars** cuts off nothing.
- Texts, stickers and small pictures keep their place in the frame. Titles that would be too wide become smaller.

## Record your voice, or have text read aloud

- **Record voice**, on the Audio page: choose the microphone, check that the bar moves, and press **Record**. The timeline plays along, so
  wear headphones. The recording is added at the playhead and saved in `Music\Framewright`.
- **Text to speech**, beside it: type something, choose a voice and press **Listen**, then **Add to timeline**. To read text that is on
  the timeline, select it first. Each text is then read where it begins.
- The voices are those of your system. Add more, also in other languages, in Windows under **Settings > Time & Language > Speech**, and on a Mac
  under **System Settings > Accessibility > Spoken Content**. Linux needs the package `espeak-ng`. Check the terms of Microsoft or Apple before you use them in a video you sell.

- **Voice changer**, in the Audio tab of Details, has 18 voices, such as a robot, a giant, a telephone and a cave. It works on any sound.

## Blurred background

A vertical video in a wide frame, or the other way round, leaves empty bars. Select the clip and choose **Blurred background** in the Video tab
of Details: a large, blurred copy of the picture fills them. To do this for every clip while changing the shape, choose *Show everything, on a
blurred background*.

## Remove the background

Select a video or photo and switch on **Keep only the people** in the Video tab of Details, or choose **Clip > Remove background**. No green screen is
needed. Put what should be behind them on the track below. Together with **Blurred background**, the place stays but is out of focus.

- It is made for people close to the camera, as in an interview. Groups far away, people seen from behind, animals and things are not found well.
- Everyone close by is kept, also someone who walks past. Use a mask for who should go.
- It takes about 30 ms for each picture with a graphics card, so playback of several such clips can stutter. Without one it takes far longer.

## Hide faces

Select a video or photo and press **Blur faces** or **Mosaic** in the Effects tab of Details, or **Clip > Blur faces**. Every face is found and
hidden, and followed as it moves.

- **Watch the whole clip before you share it.** A face that is turned away, covered, dark or very small can be missed. Cover one by hand with an
  ellipse from the Mask tab, and choose what it is used for there.
- Each face has its own mask in the Mask tab, the largest first. Click one to see where it is, and drag it if it is off. Delete a mask to show that
  face. Someone who looks away for more than a second can have more than one.
- Do this after trimming, changing the speed and changing the shape. If you make the clip longer later, press the button again.
- Faces are found on your computer. The app does not know who they are. The project file keeps where they are in the picture.

## Crop and straighten

Select a clip and press **Crop** above the timeline, or **C**. Drag the edges or corners, choose a shape such as 9:16 or 1:1, and
straighten a slanted picture with the slider. The edges can also be set, and animated, in the Video tab of Details.

## Steady pictures, scenes and slow motion

- **Stabilise**, in the Video tab of Details, takes away the shaking of the camera. *Less cropping* keeps more of the picture, and
  *Smoothest* is the calmest. Very strong shaking is only partly taken away, because otherwise the edges would show.
- **Split into scenes**, in the Clip menu or with a right-click, cuts a video wherever the picture changes to another shot. It finds hard
  cuts, not slow fades.
- **Smooth slow motion**, in the Speed tab, works below 100%. *Make new frames* works out the movement between two frames, and
  *Blend frames* mixes them. Footage filmed at 60 or 120 frames per second looks best.

## Blend modes

**Blend mode**, in the Video tab of Details, decides how a clip mixes with what is below it. *Screen* and *Add* make the black of a light leak or
fire see-through, *Multiply* does so with white paper, and *Colour* tints. There are 21.

## Advanced tools

**Filters and animations.** A clip has one filter at a time, and a new one replaces it. Its strength is in the Effects tab of Details.
Animations make a clip arrive, leave, or move the whole time.

**Speed curves.** In the Speed tab, choose Montage, Hero, Bullet, Jump, Flash in or Flash out. The clip keeps using the same footage,
so its length changes. The points can be moved in **Keyframes**.

**Text.** Double-click a style in **Text**, then type in Details, or double-click the text in the preview. Fonts, outline,
shadow, background, animation and spoken-word highlights are in the Text tab of Details. "Use this style for all text on
the track" restyles all captions at once.

**Subtitles.** The button under the text styles imports and exports SRT files. 
**Captions by themselves.** "Make captions from speech" under the text styles writes down what is said and puts it on the timeline, word by
word. The first time, it downloads a speech model: 78 MB for the smallest, 148 MB for Base. The window shows the size, and you can cancel. A
larger model makes fewer mistakes and takes longer. Read the captions through, because names and unclear speech can come out wrong.

**Tracking.** Select a clip, open **Track** in Details, and choose:

- *Point*: click a small detail.
- *Object*: drag a box around a face or an object.
- *Flat surface*: click the four corners of a screen or sign.

Then "Attach text", or select another clip and choose what it follows. If the box drifts, go to that frame, drag it back
and press "Continue from here". To make a mask follow something, use "Track what is inside this mask" in the Mask tab.

**Colour.** The **Colour** tab has light and colour, white balance, LUT files (.cube), colour wheels and curves. **Scopes** is
beside the Library. To grade several clips at once, select them all, or add an adjustment layer from **Layers** above them.

**Sound.** The **Audio** tab has volume, pitch, sound effects, "Turn down under speech" and "Find beats". Volume, pan and
loudness of each track are in the **Mixer** tab beside the timeline.

**Compound clips.** Select clips and press Alt+G to turn them into one. Double-click it to change what is inside.

## Saving, and getting work back

- **Ctrl+S** saves. The version before the last save is kept beside the project as `.fwproj.bak`. If a project is damaged,
  the app offers to open that one.
- While there are unsaved changes, the app keeps a copy about every 20 seconds. After a crash or a power cut it offers to
  restore it when you start the app again.
- If you move media, its tile says "File missing". Right-click it and choose **Locate file**. Other missing files in the same
  folder are found at the same time. Media next to the project, or in a folder beside it, is found by itself when you move
  them together.

## Exporting

- Presets set the size for YouTube, TikTok, Facebook and Instagram. Choose **Custom** for any other size.
- **H.264** plays everywhere. **H.265** and **AV1** make smaller files that older devices may not play.
- The bitrate suggested suits uploading. Raise it for footage with a lot of movement or grain.
- The graphics card makes exports much faster. Switching it off takes longer and gives slightly better pictures at the same size.
- You can keep editing while it exports, and add more exports to the queue.
- An export that is cut off leaves a file ending in `.part.mp4`. You can delete it.

## Smooth playback with 4K footage

**Playback > Make proxies for large footage** writes a light 1280-pixel copy of every clip of 2560 x 1440 and up, while you
carry on working. For smaller footage, right-click it in the media list. Footage with a proxy is marked "Proxy".

- The preview uses proxies by itself. The **Proxies** button below the picture switches between them and the originals.
- Exports always use the originals.
- **Playback > Delete proxies** shows how much space they take and frees it. They can be made again at any time.
- If large footage looks wrong or fails to play, switch off **Playback > Decode with the graphics card**. The app also goes
  back to the processor by itself when the card reports a fault.

## Keys

F1 in the app lists these together with the mouse gestures.

| Key | Action |
|---|---|
| Space | Play or pause |
| Left / Right, with Shift | One frame, 10 frames |
| Up / Down | Previous / next cut or marker |
| Home / End | Start / end |
| S | Split at the playhead |
| Delete, Shift+Delete | Delete; delete and close the gap |
| Ctrl+X, C, V, D | Cut, copy, paste at the playhead, duplicate |
| Ctrl+Z, Ctrl+Y | Undo, redo |
| Ctrl+G, Ctrl+Shift+G | Group; ungroup, which also unlinks sound |
| Alt+G | Make a compound clip |
| T | Add text at the playhead |
| P | Pen mask |
| C | Crop and straighten |
| Shift+F | Freeze frame for two seconds |
| M | Add or remove a marker |
| N, R | Snapping on or off; close gaps while trimming and deleting |
| Ctrl+wheel, + and -, Shift+Z | Zoom; show the whole timeline |
| Ctrl+N, O, S, Shift+S, I, E | New, open, save, save as, import, export |

With the mouse: drag clips to move them and their edges to trim. Drag above the top track or below the bottom one
for a new track. Ctrl+click adds to the selection, and Alt+click picks one clip out of a group. Escape cancels a
drag. Right-click a track's name to rename, add or delete tracks. Dropping a clip onto others overwrites them.

## If something goes wrong

| What you see | What to do |
|---|---|
| Playback stutters | Make proxies, or choose Half or Quarter below the picture |
| The picture is wrong or black with large footage | Switch off **Playback > Decode with the graphics card** |
| "Preview unavailable" | Update the driver of your graphics card. The app uses slow software drawing if there is none |
| A file is not accepted | It may be damaged or protected. Try it in another player |
| An effect has no result | Check that its clip is selected and the effect is switched on in Details |
| A message says something went wrong | Save under a new name. The details are in `%LOCALAPPDATA%\Framewright\log.txt` |

## Privacy

The app works without an internet connection. Only the Audio and Stock pages of the Library use one, and the first use of a model for captions. They send the words you search for
to openverse.org or commons.wikimedia.org, and already look for something when you open them. Listening, small pictures and downloads come from there
or from the website that has the file, such as Jamendo, Freesound or WordPress. They see your internet address, as any website does. The model for captions comes from huggingface.co. Nothing about you, your project or your videos is sent. The log on your computer contains names
of files you open and addresses of sounds that could not be played.

The parts that remove backgrounds come from Microsoft. The app switches their usage reports off, but the terms of DirectML say that it may send some
to Microsoft.

## Sharing the app

Framewright is free. You may use it for anything, give the installer to anyone, and change it. Your videos are yours. Music, photos and stickers from others
keep their own terms, and so do the voices of your system.

## Not included

- Separating a voice from music. Until then, use the sound effect "Remove or keep the centre voice". That works on stereo music with the voice in the middle, and never removes it completely.
- A library of templates.
- The music, fonts, stickers and templates of other apps. They may only be used there. Songs from the charts are not in the Audio page either.

## Known limits

- Changing speed also changes pitch, unless "Keep pitch when speed changes" is on. Large changes then sound rough.
- Tracking follows what it can see. It loses plain surfaces without detail, strong motion blur and very fast movement.
  *Object* also knows people, animals and cars again when they turn or in the next shot, but similar things close together can confuse it.
  Where something is hidden, the track moves in a straight line until it is seen again.
- Interlaced footage from old cameras and TV shows fine lines in movement, because it is not deinterlaced.
- The whole app has been tested on generated footage only, on one computer with an AMD graphics card.
- "Turn down under speech" listens for loudness, so on a track with music it reacts to the music too.
- Text in Arabic, Hebrew and similar scripts animates by line, not by letter or word.
- Text can only follow something in the same timeline, so put both into the same compound clip.
- Fonts and LUTs are linked, not copied into the project. Keep them with it when you move it.
- Slow motion repeats frames unless "Smooth slow motion" is on. New frames can look smeared around fast things, and where something comes
  out from behind something else. Tracking on such a clip can be off by less than a frame.
- Following a subject into another shape was tried on six real videos. It kept the speaker in an interview, dancers and groups in view, and
  partly missed a cyclist seen from behind and an animal as wide as the picture. Clips with position, size or rotation that changes keep their middle.
- Emoji are drawn by Windows or macOS, so they look different on each. Check the terms of Microsoft or Apple before you use them in a video you sell.
- Macs and Linux lack the fonts of Windows that the app's text styles use. Free fonts take their place there, so text looks a little different.
- Away from Windows, removing backgrounds runs on the processor and takes longer.
- Stabilising does not take away the wobble ("jelly") that phone cameras add to fast movement.
- Recording has been tested with a made-up microphone only, so check the first one. If it is not in time, drag it.
- A transition at a cut shows a little more of both clips than the timeline does. Where a clip was not trimmed there is nothing more, so its picture stands
  still and its sound stops at the cut. Trim both clips a little to avoid that.
- A speed ramp made with keyframes keeps the clip's length, and holds the last frame if the footage runs out.
- A mask shape can only blend between keyframes with the same number of points. The app keeps them equal.
- The chroma key is tested on generated green screens, not on real footage.
- Ripple only shifts tracks that contain a clip being changed, so other tracks can go out of step with them.
- Timecode is non-drop-frame, so at 29.97 fps it runs slightly slower than a wall clock.
- HDR footage (PQ and HLG) is converted to standard colour, and exports are standard 8-bit video. There is no HDR export.
  Dolby Vision and HDR10+ data in a file is ignored. The conversion is tested by calculation, not on real HDR footage.
- Proxies are made one after the other, and not for footage with transparency.
- Without proxies, several 4K clips on top of each other can skip pictures, and the app can use about 6 GB of memory.
- Decoding on the graphics card is used from 2560 x 1440 up, and has run on an AMD card only.
- Images larger than 8192 pixels are reduced to that size.
- Waiting exports are lost if the app is closed.
