# Settings

## recap.json

| Key | Meaning | Default |
|---|---|---|
| `year` | Year that ends. The next one rolls in | 2026 |
| `seconds` | Length, 9 to 30 | 13.9 |
| `media` | Folders to read, with subfolders | |
| `base.src` | Opening shot: video or photo. `null` uses a blurred photo | `null` |
| `base.start` | Second where the opening shot starts | 0 |
| `base.x` | Which part of a wide shot to keep: 0 left, 1 right | 0.5 |
| `base.lut` | LUT for a Log opening shot | `null` |
| `music.src`, `music.start` | Song and the second where it starts | `null`, 0 |
| `music.hit` | Second of the video where the wall starts to fall. `null` finds it | `null` |
| `landmarks` | Boxes that no card may cover before the hit, as `[left, top, right, bottom]` from 0 to 1. Good for a monument behind the person | `[]` |
| `head` | Box of the head in the same format, if the automatic one is wrong | `null` |
| `match_colour` | 0 leaves every photo as it is, 1 evens them out | 0.8 |
| `luts` | `{"pattern": "file.cube"}` for Log clips, for example `{"*_LOG_*": "~/luts/camera.cube"}` | `{}` |
| `font` | Path of another font for the year | `null` |
| `seed` | Another number gives another layout | 1 |

After changing `media`, run `scan` again. For anything else, `plan` is enough.

## choices.json

`friends`, `me`, `scenery`, `best` and `skip` are lists of the numbers on the sheets. The numbers stay the same when you scan again.

`framing` corrects one photo. Shapes are `h` (16:9), `v` (3:4) and `c` (4:3). `x` and `y` go from 0 to 1, `zoom` 1 is everything that fits, and `null` forbids a shape:

```json
{"framing": {"42": {"v": {"x": 0.3, "y": 0.1, "zoom": 1.2}, "h": null}}}
```

## How many photos

About 450 different ones fill the liveliest version. With fewer, the cards change less often so that nothing repeats, and around 120 is the minimum. Mix vertical and horizontal. Between 30 and 50 with friends is a good number.

## Files in the project

`catalog.json` (what was found), `plan.json` (where everything goes), `cache/` (decoded cards, safe to delete), `sheets/`, `preview.jpg`, `recap.mp4`.
