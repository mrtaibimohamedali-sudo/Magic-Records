# Magic Records editor workflow

Separate project from Brain Rush Quiz and Payhip; don't mix them.

Goal: make short-form edits (anime, movies, games, cars) to Magic Records songs (labels: Magic Phonk,
Magic Speed Garage) for their editor program. The plan is in `PLAN.md`.

- "next edit" → follow `.claude/skills/next-edit/SKILL.md`. The user uploads only the clips and song you ask for; you do
  the research, edit, QA and delivery.
- Engine: `python3 -m mm.pro --help` (`mm/music.py` song analysis, `mm/shots.py` footage analysis,
  `mm/pro.py` storyboard + curated picks + per-frame renderer (4:5 default): tracking camera, speed ramps, transitions, grade, logo, outro).
  `mm/edit.py` is the old v1 cut-and-paste engine (rejected); only its invisible-lyrics mask is worth porting.
- Setup in a fresh container: `pip install -r requirements.txt` (ffmpeg is preinstalled).
- Media never goes in git: `inbox/` and `out/` are ignored.
