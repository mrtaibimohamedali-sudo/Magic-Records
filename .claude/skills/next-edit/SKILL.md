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

Uploads land in `/root/.claude/uploads/<session>/`. Copy them to `inbox/<NNN-slug>/` (song as `song.*`).

```
python3 -m mm.edit --song inbox/<id>/song.mp3 --clips inbox/<id> --style <velocity|anime|phonk> \
  --length 20 --out out/<id>/<id>_v1.mp4
```

Options: `--start <s>` to force the song section (default: auto-picks the drop), `--aspect 9:16|16:9|4:5`,
`--seed N` for a different shot order, `--lyrics` to time sung words, `--trim-end N` to skip end cards.

## 4. Check it yourself before showing the user

- The run prints a QA report: `ok` must be true (exact length, no black gaps).
- Open the `_sheet.jpg` contact sheet and look at it: no subtitles or watermarks, no repeated shot back
  to back, action shots on the drop, colour grade consistent. If something is off, change the seed, the
  start or the clips and render again.
- Make 2 variants when it is cheap (a different seed or a different song section) and pick the best one.

## 5. Deliver

- Send the final mp4 with SendUserFile, plus 1 line on what it is and the caption/hashtags to post with it.
- Append a line to `edits/log.md`: date, id, franchise, style, song, length, file.
