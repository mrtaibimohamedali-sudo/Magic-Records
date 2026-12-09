# Magic Records Editor Workflow — Plan

Goal: get accepted into the Magic Music editor program (Magic Phonk + Magic Speed Garage) and then deliver
high-volume, high-quality short-form edits ($2–$10 each, 3–5 releases/week, briefs of ~5 videos in 48h).

## What the label asks for (from editor.magicrecords.io)

- Brief = song + edit type (Velocity / Anime / Car …) + 3 reference links + 48h deadline + N videos + creative notes.
- Flow: brief → accept → deliver (upload or Drive/Frame.io/TikTok-draft link) → review/changes → approved = paid.
- Wants variety (anime, gaming, phonk, lifestyle, movies) at one quality bar, "hooks that travel".
- Application: email 1–2 example edits using any Magic Music song to the address on their page.

## What the 3 example edits do (measured)

| Example | Style | Tempo | Length* | What makes it work |
|---|---|---|---|---|
| Anib4l_edits (JJK / Yuji) | Anime **lyric** edit | ~112 bpm | ~26 s | One sung word on screen at a time (big bold white, cyan edge), cut/flash on words, 2nd half switches to dark pink grade + shake + motion blur |
| krantix (Spider-Man) | Movie **velocity** edit | ~96 bpm | ~18 s | Slow cinematic start → spin/zoom camera moves, comic-panel cut-out overlays flashing on beats, glow, colour grade, speed ramps |
| kugirlasu (Alysa Liu × Maki) | Trend **crossover** edit | ~129 bpm | ~22 s | Rides a news moment: real footage + anime twin, headline screenshots, meme frame, B&W + pink duotone and invert flashes on hits |

*Downloads include a ~4–5 s TikTok end card; the edits themselves are 17–27 s. Most cuts land on a vocal or drum onset, not only on the bar.

## Pipeline

```
 trend scout ─► source finder ─► download/inbox ─┐
                                                  ├─► edit planner (style recipe) ─► render ─► QA ─► deliver
 Magic song  ─► music analysis (beats, drop, lyrics)┘
```

1. **Trend scout** — YouTube Shorts trending/hashtag search (TubeAlfred, works now) + TikTok (needs network
   access). Output: weekly report of which franchises/formats are hot (e.g. new anime season, a movie trailer,
   a sports moment) and which edit style fits each Magic song.
2. **Source finder** — for each idea, links to clean raw scenes (no subtitles, no watermark, highest
   resolution) for you to download and drop into `inbox/`, or downloaded automatically with yt-dlp.
3. **Music analysis** — librosa beats/downbeats + onsets, energy curve to find the drop and pick the best
   15–25 s window, Demucs vocal split, faster-whisper word timestamps (for lyric edits, Spanish too).
4. **Clip analysis** — PySceneDetect shot split, motion score per shot (action shots go on the drop,
   calm shots on the intro), skip shots with burned-in text.
5. **Edit planner** — style recipes as data: `velocity`, `anime-lyric`, `car-phonk`, `crossover`.
   Each maps music events → cuts, speed ramps, zoom/shake, flash, grade, text.
6. **Render** — FFmpeg (speed ramps, grade, scaling) + Remotion (text, overlays, shake, flashes,
   composition). 1080×1920, 30/60 fps, high bitrate, song as the master audio.
7. **QA** — auto checks: cuts within ±1 frame of target beat, length, no black/frozen frames, no foreign
   watermark, loudness; contact-sheet preview for a fast human yes/no.
8. **Brief tracker** — `briefs/<id>/brief.json` in the label's own format (song, type, refs, deadline,
   count) → N numbered exports ready to upload.

## Honest limits

- Automation gives clean, beat-perfect edits fast (the volume part). The very top "velocity" look
  (3D camera, rotoscoped cut-outs like krantix) still needs a human finishing pass in CapCut/After Effects;
  the workflow will export cut markers so that pass is quick.
- The label is fine with movie/anime footage, but copyright claims on the posting account are still possible.

## Phases

0. Setup (this session): repo, analysis tools, plan.
1. **Application edits**: 2 standout edits (one Magic Phonk, one Magic Speed Garage) → email to the label.
2. Core pipeline: music analysis + clip analysis + `velocity` and `anime-lyric` recipes + render + QA.
3. Trend scout + source finder, `car-phonk` and `crossover` recipes, brief tracker.
4. Tune on label feedback (change-note patterns become recipe rules).
