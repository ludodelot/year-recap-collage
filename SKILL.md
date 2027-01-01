---
name: year-recap-collage
description: Make a vertical year recap video (2026 to 2027) from someone's own photos and clips. Cards float around them and pass behind, then drop on the beat until they cover the screen. Use when the user wants a year recap, year in review, photo collage reel, photo dump video or end-of-year montage from a folder of photos and videos.
---

# Year recap collage

A 1080x1920 video of about 14 seconds. It opens on a shot of the person with the old year on their back. Photos and clips float past, some behind them. On the hit of the song a wall of cards starts to fall, covers everything and the camera pulls back while the year rolls over.

The person brings their own photos, opening shot and song. Nothing is uploaded: everything runs on their computer, and their files are only read.

## Before starting

Run `scripts/doctor.sh` and do what it lists. Then use the environment it describes:

```bash
PY=~/.claude/skills/year-recap-collage/.venv/bin/python
RECAP=~/.claude/skills/year-recap-collage/scripts/recap.py
```

Ask for these in one message, and go ahead with what is there:

1. The folder or folders with the year's photos and videos. One subfolder per trip or month helps to spread them out.
2. An opening shot: a clip of 6 seconds or more, or a photo, where they are seen from behind or from the side with open space around. Optional.
3. The song, and from which second. Optional: without it the video is silent and the song goes on in the app.
4. Who must not appear, and photos they do not like.

Work in a project folder next to their media, never inside this skill.

## Steps

```bash
$PY $RECAP init  PROJECT --media FOLDER --base OPENING.mp4 --music SONG.m4a --year 2026
$PY $RECAP scan  PROJECT
$PY $RECAP plan  PROJECT
$PY $RECAP preview PROJECT
$PY $RECAP render PROJECT
$PY $RECAP check PROJECT
```

**After `scan`, look at every sheet** in `PROJECT/sheets` and fill `PROJECT/choices.json` with the numbers:

| List | What goes in it |
|---|---|
| `friends` | The person with friends or family. These get the biggest places |
| `me` | The person alone |
| `scenery` | Photos where the faces are only passers-by |
| `best` | Photos that deserve a good place |
| `skip` | Out: strangers, bad faces, someone who asked not to appear, screenshots |

Photos with faces that are in no list are left out. That is on purpose: a detector cannot tell a friend from a stranger. Look at the `scenery` sheets too, because people from behind or in silhouette have no detected face.

If `scan` warns that faces could not be searched for (no macOS), only listed photos are used. Put the places in `scenery` as well, after looking at each one.

If it is not clear who somebody is, ask. Show the sheet and name the numbers.

**After `preview`, look at the stills** before rendering. Check the points in [references/review.md](references/review.md). Fix with `choices.json` or `recap.json` ([references/config.md](references/config.md)) and run `plan` and `preview` again.

**After `render`, run `check`** and look at the video. Then give the person the path of `recap.mp4`.

## Rules learned the hard way

- Each photo once, and only one of each group of near-identical shots. Repetition is the first thing people notice. `plan` says if something repeats; the cure is more photos, not more effects.
- Mostly their own photos. Ask for the camera and phone originals, not copies that went through a chat.
- Faces whole and never cut. Groups need the larger cards.
- Cards change with a hard cut. No fades, zooms, flashes, borders, grain or vignette: they look like a template.
- Natural colour. `match_colour` brings photos closer to each other; lower it if the result looks processed.
- A photo that is mostly empty sky or a dark room wastes its card. Skip it.
- When they reject a photo, put it in `skip` and swap it. Do not redesign the video.
- Never use a photo that looks AI-made or edited into a false situation unless they ask for it.

## Limits

- Songs are usually copyrighted. For Instagram or TikTok, render without music and add the song in the app, or keep the file private. `music.hit` tells where the drop must fall.
- The person cut-out and the face search need macOS. Elsewhere, cards pass in front of the person, and heads are not framed automatically: check them one by one.
- Log footage needs the camera maker's LUT, set in `luts`. iPhone HDR is converted by itself.
