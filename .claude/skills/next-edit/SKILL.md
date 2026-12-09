---
name: next-edit
description: Run when the user says "next edit" (or "new edit"). Research what edit to make for Magic Records, tell the user exactly which clips and song to upload, then make, check and deliver the edit with the mm engine.
---

# Next edit

The user only uploads the clips and song you ask for. You do everything else.

## 1. Research (before asking for anything)

- Read `edits/log.md` so you don't repeat a franchise or style used in the last 5 edits.
- Find what is trending in short-form edits right now:
  - TubeAlfred: `youtube_trending_shorts`, `youtube_search_hashtag` for #animeedit #velocityedit #phonkedit
    #caredit #movieedit #edit, and `youtube_search_query` for "<franchise> edit" with recent results.
  - WebSearch: new anime episodes/seasons this week, movie/trailer releases, viral sports or news moments
    (the crossover style rides these), and what TikTok edit formats are trending.
- Match to a Magic label:
  - **Magic Phonk**: dark, hypnotic, drift, car, villain/fight anime → style `phonk` or `velocity`.
  - **Magic Speed Garage**: fast, high-energy, bright → style `velocity` or `anime` (lyric) if the song has vocals.
- Pick ONE idea. Back it with evidence: links and view counts of 2–3 recent edits of that subject.

## 2. Tell the user what to upload (one short message)

- The idea in one line, plus why it should do well (the evidence).
- **Clips**: 3–6 specific scenes, each with title, episode or scene and a timestamp if known, plus what to search
  ("<title> 4K raw scenes no subtitles"). Rules: highest resolution available, no subtitles, no
  watermarks, not already-edited fan edits, a total of about 1–3 minutes of footage.
- **Song**: which Magic Records song (or "any Magic Phonk song with a hard drop"), as mp3/wav, full track.
- Then stop and wait for the upload.

## 3. Make the edit

Uploads land in `/root/.claude/uploads/<session>/` (or come from a Drive folder via `gdown`). Copy them to
`inbox/<NNN-slug>/` (song as `song.*`, cover art as `cover.jpg`). Ask for the cover art + exact title/artists
(Spotify screenshot) with the song: the outro needs them.

```
python3 -m mm.pro --song inbox/<id>/song.mp3 --clips inbox/<id> --cover inbox/<id>/cover.jpg \
  --title "<Song>" --artists "<A, B>" --out out/<id>/<id>_pro.mp4 [--range 0 5]
```

What it does: picks the song window so the drop lands ~30% in; build-up (half speed, monochrome with only the
cover's accent colour, soft flashes) -> drop (hardest shot, flash + zoom + RGB) -> velocity ramps (optical-flow
slow-mo into motion-blurred speed-up) with zoom/whip/glitch transitions and tracked virtual camera -> Magic
Records logo slam + corner bug -> cover-art / Spotify outro card. Native source resolution, crf 14.
Options: `--length`, `--start`, `--aspect 9:16`, `--seed`, `--range a b` (render only part: use for 5 s previews).

## 4. Check it yourself before showing the user

- Preview 5 s around the drop and the outro with `--range` first; the full 20 s render takes ~3 min.
- Look at a contact sheet (`ffmpeg -i out.mp4 -vf "fps=1.5,scale=384:-1,tile=4x8" -frames:v 1 sheet.jpg`):
  no subtitles or watermarks, action on the drop, the grade keeps the accent colour, the logo has alpha.
- Run `blackdetect` for black gaps.
- Make 2 variants when it is cheap (a different seed or a different song section) and pick the best one.

## 5. Deliver

- Send the final mp4 with SendUserFile, plus 1 line on what it is and the caption/hashtags to post with it.
- Append a line to `edits/log.md`: date, id, franchise, style, song, length, file.
