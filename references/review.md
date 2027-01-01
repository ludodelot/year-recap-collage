# What to check before rendering

Look at `preview.jpg`, then at single frames in detail with `preview PROJECT --frames 40,160,240`. There are 24 frames per second.

1. **People.** Is there anyone in a large card that the person does not know? Put that number in `skip`.
2. **Faces.** No head cut by the edge of a card or hidden under the year. Correct with `framing`.
3. **Repetition.** `plan` must say that nothing repeats. Also look for photos that are different but look the same, and skip one.
4. **Opening.** The head and the year are clear of cards. If the head is covered, set `head`. If a monument matters, add it to `landmarks`.
5. **Friends.** They appear before the hit and at the end, not only in the wall.
6. **Colour.** Skin looks like skin. If not, lower `match_colour`. Grey, washed-out clips are Log: set `luts`.
7. **Sound.** The wall starts to fall on the drop of the song. If not, set `music.hit`.
8. **Ending.** The last second is calm and the wall covers the whole screen.

To find the number of a photo you see in the preview, look for it in the sheets.
