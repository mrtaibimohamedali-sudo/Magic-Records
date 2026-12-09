# Magic Records editor workflow

Separate project from Brain Rush Quiz and Payhip; don't mix them.

Goal: make short-form edits (anime, movies, games, cars) to Magic Records songs (labels: Magic Phonk,
Magic Speed Garage) for their editor program. The plan is in `PLAN.md`.

- "next edit" → follow `.claude/skills/next-edit/SKILL.md`. The user uploads only the clips and song you ask for; you do
  the research, edit, QA and delivery.
- Engine: `python3 -m mm.edit --help` (`mm/music.py` song analysis, `mm/shots.py` footage analysis,
  `mm/edit.py` planner + ffmpeg renderer + QA). Styles are data in `RECIPES` in `mm/edit.py`.
- Setup in a fresh container: `pip install -r requirements.txt` (ffmpeg is preinstalled).
- Media never goes in git: `inbox/` and `out/` are ignored.
