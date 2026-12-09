# Magic Records editor workflow

Separate project from Brain Rush Quiz and Payhip; don't mix them.

Goal: make short-form edits (anime, movies, games, cars) to Magic Records songs (labels: Magic Phonk,
Magic Speed Garage) for their editor program. The plan is in `PLAN.md`.

- "next edit" → follow `.claude/skills/next-edit/SKILL.md`. The user uploads only the clips and song you ask for; you do
  the research, edit, QA and delivery.
- Engine: `python3 -m mm.pro --help` (`mm/music.py` song analysis, `mm/shots.py` footage analysis,
  `mm/pro.py` storyboard + optional curated picks + per-frame renderer (source aspect default: the user prefers landscape): tracking camera, speed ramps, transitions, grade, logo, outro).
  `mm/edit.py` is the old v1 cut-and-paste engine (rejected); only its invisible-lyrics mask is worth porting.
- Setup in a fresh container: `pip install -r requirements.txt` (ffmpeg is preinstalled).
- Media never goes in git: `inbox/` and `out/` are ignored.

## Session memory (chats don't share context: read this first)

- `edits/STATUS.md` = where we are now and what is pending. Update it and push at the end of every turn that
  changes the state (asked the user for files, delivered an edit, got feedback).
- `edits/log.md` = every delivered edit. `edits/picks/` = the shot lists used.
- Files come in through the user's Google Drive folder (link in STATUS.md) with `gdown --folder`; a new
  `doc-XX-9s-docs.googleusercontent.com` download host may need allowing (update_environment).
