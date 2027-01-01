# year-recap-collage

[![ci](https://github.com/ludodelot/year-recap-collage/actions/workflows/ci.yml/badge.svg)](https://github.com/ludodelot/year-recap-collage/actions/workflows/ci.yml) [![license: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

A Claude Code skill that turns your photos and videos of the year into a vertical recap. Your photos float around you, some behind you, and on the drop of the song they fall until they cover the screen while 2026 becomes 2027.

Everything runs on your computer. Your photos are never uploaded or modified.

```mermaid
flowchart LR
  A[Your photos and clips] --> B[scan: faces, quality, duplicates]
  B --> C[You choose who appears]
  C --> D[plan: one place for each photo]
  S[Your song] --> D
  O[Your opening shot] --> D
  D --> E[preview]
  E --> F[1080x1920 video]
```

## Install

You need [Claude Code](https://claude.com/claude-code), Python 3.10 or later and ffmpeg. macOS is recommended: it finds faces and cuts out the person with Apple Vision.

```bash
git clone https://github.com/ludodelot/year-recap-collage ~/.claude/skills/year-recap-collage
```

```bash
python3 -m venv ~/.claude/skills/year-recap-collage/.venv && ~/.claude/skills/year-recap-collage/.venv/bin/pip install -r ~/.claude/skills/year-recap-collage/requirements.txt
```

```bash
~/.claude/skills/year-recap-collage/scripts/doctor.sh
```

## Use it

Open Claude Code and ask:

> Make my 2026 recap with the photos in ~/Pictures/2026. Open with IMG_1234.MOV, where you see me from behind, and use this song: ~/Music/song.m4a

In Spanish it works too:

> Hazme el recap del año con las fotos de ~/Pictures/2026

Claude makes contact sheets, asks who should appear, shows you a preview and renders the video.

**What to bring**

- At least 120 photos and clips, better 450. Vertical and horizontal, and 30 to 50 with friends.
- A clip of 6 seconds or more of you from behind, with open sky or space around you.
- A song with a clear drop around second 6 or 7.

## What is inside

| File | What it does |
|---|---|
| [SKILL.md](SKILL.md) | Instructions for Claude |
| [scripts/recap.py](scripts/recap.py) | The commands: init, scan, plan, preview, render, check |
| [scripts/library.py](scripts/library.py) | Reads the media, finds faces and near-identical shots, frames every face |
| [scripts/layout.py](scripts/layout.py) | Places the floating cards and builds the wall |
| [scripts/engine.py](scripts/engine.py) | Camera, colour and drawing |
| [references/config.md](references/config.md) | All the settings |
| [references/review.md](references/review.md) | What to check before rendering |

## Good to know

- Photos with faces that you do not list are left out, so strangers do not end up in your video by accident.
- No photo is used twice unless there are not enough, and then it tells you.
- Songs usually have copyright. To post on Instagram or TikTok, render without music and add the song in the app.
- Linux works, without the person cut-out. Faces cannot be searched for reliably there, so only the photos you list are used. Windows is not tested.

## License

[MIT](LICENSE), for the code. Your photos, your videos and your music stay yours and their authors'.
