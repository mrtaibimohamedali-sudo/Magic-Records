"""Make a beat-synced edit.

python -m mm.edit --song song.mp3 --clips inbox/ --style velocity --out out/edit.mp4
"""
import argparse, glob, json, os, random, shutil, subprocess, tempfile
import numpy as np
from . import music, shots as shotmod

FPS = 30
FONT = "/usr/share/fonts/opentype/inter/Inter-Black.otf"
VIDEO_EXT = (".mp4", ".mov", ".mkv", ".webm", ".m4v")

# Pink/magenta duotone used for the "drop" half of anime edits (like the Anib4l example).
PINK = "format=gray,format=rgb24,lutrgb=r='min(255,val*1.15)':g='val*0.38':b='val*0.62'"

RECIPES = {
    # Movie / game velocity: speed ramps, zoom punches, white flash + RGB split on big hits.
    "velocity": dict(grade="eq=contrast=1.12:saturation=1.25:gamma=0.95,unsharp=5:5:0.6",
                     ramp=True, punch=0.14, shake=0, flash="white", rgb=8, text=False, drop_grade=None),
    # Anime: one sung word on screen at a time, shake, pink duotone on the drop.
    "anime": dict(grade="eq=contrast=1.1:saturation=1.3,unsharp=5:5:0.5",
                  ramp=False, punch=0.08, shake=22, flash="white", rgb=10, text=True, drop_grade=PINK),
    # Car / drift phonk: dark, crushed, heavy shake, ramps.
    "phonk": dict(grade="eq=contrast=1.3:saturation=0.75:brightness=-0.05,colorbalance=rs=0.06:bs=0.08,vignette=PI/4",
                  ramp=True, punch=0.12, shake=30, flash="black", rgb=12, text=False, drop_grade=None),
}
SPLICE_TINT = "hue=h=180:s=1.6,eq=gamma=1.9:contrast=1.15"  # invisible lyrics: same scene, opposite colour, shadows lifted so dark scenes still read
SIZES = {"9:16": (1080, 1920), "16:9": (1920, 1080), "4:5": (1080, 1350)}


# ---------------------------------------------------------------- plan
def cut_points(m, words, min_gap):
    pts = {0.0}
    beats = m["beats"]
    for i, b in enumerate(beats):
        e = music.energy_at(m, b)
        if e >= 0.35 or i % 2 == 0:  # quiet parts: cut every 2nd beat
            pts.add(b)
    for t, s in m["onsets"]:  # loud parts: also cut on strong hits between beats
        if s > 0.55 and music.energy_at(m, t) > 0.7:
            pts.add(t)
    for w in words or []:  # lyric edits: cut where a new word starts
        pts.add(w[0])
    out = []
    for p in sorted(pts):
        if p < m["length"] - min_gap and (not out or p - out[-1] >= min_gap):
            out.append(p)
    return out + [m["length"]]


def plan(m, shots, recipe, words=None, seed=0):
    rnd = random.Random(seed)
    pts = cut_points(m, words, min_gap=0.22)
    beats = np.array(m["beats"] or [0.0])
    strong = {round(t, 2) for t, s in m["onsets"] if s > 0.75}
    ranked = sorted(shots, key=lambda s: s["mean"])
    used = {}
    segs = []
    for a, b in zip(pts, pts[1:]):
        dur = b - a
        e = music.energy_at(m, a + dur / 2)
        on_beat = np.abs(beats - a).min() < 0.03
        bi = int(np.abs(beats - a).argmin())
        big = a > 0 and (bi % 4 == 0 and on_beat or round(a, 2) in strong)
        ramp = recipe["ramp"] and dur >= 0.55 and e > 0.45
        need = dur * (0.4 * 2.0 + 0.6 * 0.5) if ramp else dur
        # calm shots for quiet parts, high-motion shots for loud parts; avoid repeats
        target = e * (len(ranked) - 1)
        def cost(i):
            s = ranked[i]
            short = max(0.0, need - (s["end"] - s["start"])) * 4
            return abs(i - target) / len(ranked) + used.get(id(s), 0) * 0.6 + short + rnd.random() * 0.15
        shot = ranked[min(range(len(ranked)), key=cost)]
        used[id(shot)] = used.get(id(shot), 0) + 1
        # in-point: the window with the most motion (loud) or least (quiet)
        L = shot["end"] - shot["start"]
        if need >= L:
            src_in, need = shot["start"], L
        else:
            t, mo = np.array(shot["t"]), np.array(shot["motion"])
            cands = np.arange(shot["start"], shot["end"] - need, 1 / 6) if shot["end"] - need > shot["start"] else [shot["start"]]
            score = [mo[(t >= c) & (t < c + need)].mean() if ((t >= c) & (t < c + need)).any() else 0 for c in cands]
            src_in = float(cands[int(np.argmax(score) if e > 0.5 else np.argmin(score))])
        segs.append(dict(t0=a, t1=b, src=shot["src"], crop=shot.get("crop"), src_in=src_in, src_len=need, energy=e,
                         big=bool(big), ramp=bool(ramp), drop=e > 0.7))
    return segs


# ---------------------------------------------------------------- render
def seg_filter(s, recipe, W, H, nframes):
    speed = s["src_len"] / (s["t1"] - s["t0"])
    P = recipe["punch"] * (1.6 if s["big"] else 1.0)
    S = recipe["shake"] * (1.5 if s["drop"] else 0.6)
    Z0 = 1.0 + (0.06 if S else 0.0)
    pf = 8  # punch decays over ~0.27 s
    f = ([s["crop"]] if s.get("crop") else []) + [f"setpts=(PTS-STARTPTS)/{speed:.4f}", f"fps={FPS}",
         f"crop='min(iw,ih*{W}/{H})':'min(ih,iw*{H}/{W})'", f"scale={W}:{H}:flags=lanczos", "setsar=1",
         "tpad=stop_mode=clone:stop_duration=3",
         f"zoompan=z='{Z0}+{P}*max(0,1-on/{pf})'"
         f":x='clip((iw-iw/zoom)/2+{S}*sin(on*2.3)*max(0,1-on/10),0,iw-iw/zoom)'"
         f":y='clip((ih-ih/zoom)/2+{S}*cos(on*1.9)*max(0,1-on/10),0,ih-ih/zoom)'"
         f":d=1:s={W}x{H}:fps={FPS}",
         recipe["grade"]]
    if s["drop"] and recipe["drop_grade"]:
        f.append(recipe["drop_grade"])
    if s["big"] and recipe["rgb"]:
        f.append(f"rgbashift=rh={recipe['rgb']}:bh=-{recipe['rgb']}:enable='lt(t,0.12)'")
    if s["big"] and recipe["flash"]:
        f.append(f"fade=t=in:st=0:d=0.1:color={recipe['flash']}")
    f.append(f"trim=end_frame={nframes}")
    return ",".join(f)


def render_seg(s, recipe, W, H, out):
    n0, n1 = round(s["t0"] * FPS), round(s["t1"] * FPS)
    nframes = n1 - n0
    if s["ramp"]:
        # fast first 40%, slow-mo last 60%: the classic velocity "whip into slow"
        k = max(1, round(nframes * 0.4))
        parts = [(s["src_in"], (k / FPS) * 2.0, k), (s["src_in"] + (k / FPS) * 2.0, ((nframes - k) / FPS) * 0.5, nframes - k)]
    else:
        parts = [(s["src_in"], s["src_len"], nframes)]
    tmp = []
    for j, (si, sl, nf) in enumerate(parts):
        sub = dict(s, src_len=sl, t0=0, t1=nf / FPS, big=s["big"] and j == 0)
        p = f"{out}.{j}.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{si:.3f}", "-t", f"{sl + 0.5:.3f}", "-i", s["src"], "-an",
                        "-vf", seg_filter(sub, recipe, W, H, nf), "-frames:v", str(nf),
                        "-c:v", "libx264", "-preset", "veryfast", "-crf", "12", "-pix_fmt", "yuv420p", p], check=True)
        tmp.append(p)
    if len(tmp) == 1:
        os.replace(tmp[0], out)
    else:
        concat(tmp, out)


def concat(files, out):
    lst = out + ".txt"
    open(lst, "w").write("".join(f"file '{os.path.abspath(f)}'\n" for f in files))
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", lst, "-c", "copy", out], check=True)


def esc(t):
    return t.replace("\\", "\\\\").replace("'", "’").replace(":", "\\:").replace("%", "\\%").replace(",", "\\,")


def finish(video, m, words, recipe, W, out):
    texts = []
    if recipe["text"] and words:
        for i, (a, b, w) in enumerate(words):
            if a >= m["length"]:
                continue
            nxt = words[i + 1][0] if i + 1 < len(words) else m["length"]
            end = min(b + 0.15, nxt - 0.01, m["length"])  # never overlap the next word
            fs = int(min(W * 0.17, W * 0.88 / (0.62 * max(len(w), 1))))  # big, but long words still fit
            texts.append(f"drawtext=fontfile={FONT}:text='{esc(w.upper())}':fontsize={fs}:fontcolor=white"
                         f":x=(w-tw)/2:y=(h-th)/2:enable='between(t,{a:.3f},{end:.3f})'")
    L = m["length"]
    cmd = ["ffmpeg", "-v", "error", "-y", "-i", video, "-ss", f"{m['start']:.3f}", "-t", f"{L:.3f}", "-i", m["path"],
           "-map", "0:v", "-map", "1:a", "-af", f"afade=t=in:d=0.03,afade=t=out:st={L - 0.35:.3f}:d=0.35",
           "-c:v", "libx264", "-preset", "slow", "-crf", "16", "-pix_fmt", "yuv420p", "-r", str(FPS),
           "-c:a", "aac", "-b:a", "320k", "-movflags", "+faststart", "-shortest", out]
    if texts:
        # "splice" lyrics: the word is a window showing the same scene in a cyan tint (CapCut Splice look)
        fc = ("[0:v]split=3[base][tint][m];"
              f"[tint]{SPLICE_TINT},format=yuva420p[tinted];"
              "[m]drawbox=x=0:y=0:w=iw:h=ih:color=black:t=fill," + ",".join(texts) + ",format=gray[mask];"
              "[tinted][mask]alphamerge[txt];[base][txt]overlay=format=auto[v]")
        cmd[cmd.index("-map"):cmd.index("-map") + 2] = ["-filter_complex", fc, "-map", "[v]"]
    subprocess.run(cmd, check=True)


# ---------------------------------------------------------------- QA
def qa(out, m, segs):
    d = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", out],
                             capture_output=True, text=True).stdout)
    blk = subprocess.run(["ffmpeg", "-i", out, "-vf", "blackdetect=d=0.15:pix_th=0.06", "-an", "-f", "null", "-"],
                         capture_output=True, text=True).stderr.count("black_start")
    sheet = out.rsplit(".", 1)[0] + "_sheet.jpg"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", out, "-vf", "fps=2,scale=180:-1,tile=10x5", "-frames:v", "1", sheet])
    rep = dict(file=out, duration=round(d, 2), target=round(m["length"], 2), cuts=len(segs) - 1,
               tempo=round(m["tempo"]), song_window=[round(m["start"], 2), round(m["start"] + m["length"], 2)],
               black_gaps=blk, ok=abs(d - m["length"]) < 0.1 and blk == 0, sheet=sheet)
    print(json.dumps(rep, indent=1))
    return rep


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--song", required=True)
    ap.add_argument("--clips", nargs="+", required=True, help="video files or folders")
    ap.add_argument("--style", choices=RECIPES, default="velocity")
    ap.add_argument("--length", type=float, default=20)
    ap.add_argument("--start", type=float, help="song start (s); default: auto-pick the drop")
    ap.add_argument("--aspect", choices=SIZES, default="9:16")
    ap.add_argument("--lyrics", action="store_true", help="time sung words (on by default for anime)")
    ap.add_argument("--trim-end", type=float, default=0, help="ignore last N s of each clip (end cards)")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()

    recipe = RECIPES[a.style]
    W, H = SIZES[a.aspect]
    files = []
    for c in a.clips:
        files += sorted(f for f in glob.glob(os.path.join(c, "*")) if f.lower().endswith(VIDEO_EXT)) if os.path.isdir(c) else [c]
    print("analysing song...")
    m = music.analyze(a.song, a.length, a.start)
    words = None
    if a.lyrics or recipe["text"]:
        print("timing sung words...")
        words = music.cached(a.song, f"words{m['start']:.2f}_{m['length']:.2f}", lambda: music.words(a.song, m["start"], m["length"]))
    print(f"analysing {len(files)} clips...")
    shots = [s for f in files for s in music.cached(f, f"shots3_{a.trim_end}", lambda f=f: shotmod.analyze(f, a.trim_end))]
    if not shots:
        raise SystemExit("no usable shots found")
    segs = plan(m, shots, recipe, words, a.seed)
    print(f"{len(segs)} shots, rendering...")
    tmp = tempfile.mkdtemp()
    try:
        parts = []
        for i, s in enumerate(segs):
            p = os.path.join(tmp, f"{i:03d}.mp4")
            render_seg(s, recipe, W, H, p)
            parts.append(p)
        body = os.path.join(tmp, "body.mp4")
        concat(parts, body)
        os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
        finish(body, m, words, recipe, W, a.out)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    json.dump(dict(music=m, words=words, segments=segs), open(a.out.rsplit(".", 1)[0] + "_plan.json", "w"), indent=1)
    qa(a.out, m, segs)


if __name__ == "__main__":
    main()
