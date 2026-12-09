"""Premium edit renderer.

Storyboard (build-up -> drop -> outro card), per-frame virtual camera with subject tracking,
velocity speed ramps with optical-flow slow-mo and motion blur, zoom/whip/flash/glitch transitions,
selective-colour grade + glow, Magic Records logo, cover-art + Spotify outro.

python -m mm.pro --song S --clips DIR --cover cover.jpg --title T --artists A --out out.mp4 [--range 0 5]
"""
import argparse, glob, json, math, os, random, subprocess
import numpy as np
import cv2
from PIL import Image, ImageDraw, ImageFilter, ImageFont
from . import music, shots as shotmod

FONT = "/usr/share/fonts/opentype/inter/Inter-{}.otf"
LOGO = os.path.join(os.path.dirname(__file__), "..", "assets", "magic_logo.png")
VIDEO_EXT = (".mp4", ".mov", ".mkv", ".webm", ".m4v")
OUTRO = 3.4
ASPECTS = {"4:5": (1080, 1350), "1:1": (1080, 1080), "9:16": (1080, 1920), "16:9": (1920, 1080)}


# ------------------------------------------------------------------ music / story
def pick_window(song, length):
    """Start so the biggest energy jump (the drop) lands ~30% into the edit."""
    full = music.analyze(song, 1e9, 0.0)
    t, e, beats = np.array(full["energy_t"]), np.array(full["energy"]), np.array(full["beats"])
    jump = lambda b: np.interp(b + 1.0, t, e) - np.interp(b - 1.0, t, e)
    cand = [b for b in beats if 5 <= b <= full["length"] - length * 0.7 - OUTRO]
    drop = max(cand, key=jump) if cand else beats[len(beats) // 3]
    start = beats[np.abs(beats - (drop - 0.3 * length)).argmin()]
    return float(max(start, 0.0)), float(drop - start)


def storyboard(m, drop, style="velocity"):
    """velocity: cuts every 2 beats in the build, every beat after the drop, plus hard hits at the peak.
    clean (real footage, tricks, stories): every 4 beats in the build, every 2 after, so each action reads."""
    beats = m["beats"]
    bi = int(np.argmin([abs(b - drop) for b in beats])) if beats else 0
    pre, post = (4, 2) if style == "clean" else (2, 1)
    pts = {0.0}
    for i, b in enumerate(beats):
        if (i - bi) % (pre if b < drop - 0.05 else post) == 0:
            pts.add(b)
    pts.add(drop)
    if style == "clean" and bi + 2 < len(beats):
        pts.discard(beats[bi + 2])  # the reveal gets 4 beats: the whole trick, in slow-mo
    for t, s in m["onsets"] if style == "velocity" else []:
        if t > drop and s > 0.6 and music.energy_at(m, t) > 0.75:
            pts.add(t)
    cuts = []
    for p in sorted(pts):
        if p < m["length"] - 0.2 and (not cuts or p - cuts[-1] >= 0.2):
            cuts.append(p)
    cuts.append(m["length"])
    if style == "clean" and len(cuts) > 3 and cuts[-1] - cuts[-2] < 0.75 * (cuts[-2] - cuts[-3]):
        del cuts[-2]  # no stub shot at the end: the ending gets a full phrase
    barlen = 4 * 60 / max(m["tempo"], 1)
    segs = []
    for i, (a, b) in enumerate(zip(cuts, cuts[1:])):
        kind = "build" if a < drop - 0.05 else ("main" if style == "clean" else "velocity" if b - a >= 0.42 else "hit")
        on_bar = any(abs((a - beats[0]) / barlen - round((a - beats[0]) / barlen)) < 0.03 for _ in [0]) if beats else False
        segs.append(dict(i=i, t0=a, t1=b, kind=kind, drop=abs(a - drop) < 0.05, bar=on_bar))
    segs[-1]["kind"] = "end"  # the story's last shot: slow hold, no whip, so the ending lands
    for sg in segs:
        if style == "clean" and sg["drop"]:
            sg["kind"] = "reveal"  # the drop shows the reveal in gentle slow-mo, readable
    return segs


# ------------------------------------------------------------------ shots
def sub_shots(shots):
    """Split long shots into distinct 1.4 s moments so one long shot isn't reused as 'new' footage."""
    out = []
    for s in shots:
        t, mo, sa = np.array(s["t"]), np.array(s["motion"]), np.array(s["sat"])
        a = s["start"]
        while a < s["end"] - 0.35:
            b = min(a + 1.4, s["end"])
            w = (t >= a) & (t < b)
            if w.any():
                out.append(dict(src=s["src"], crop=s.get("crop"), start=a, end=b, t=t[w], motion=mo[w],
                                mean=float(mo[w].mean()), peak=float(mo[w].max()), sat=float(sa[w].mean())))
            a = b
    return out


def moment_at(raw, t, dur=1.6):
    """A hand-picked moment starting at source time t (from a curated shot list)."""
    for sh in raw:
        if sh["start"] - 0.05 <= t < sh["end"] - 0.3:  # a pick right at a cut belongs to the next shot
            tt, mo = np.array(sh["t"]), np.array(sh["motion"])
            a, b = t - 0.1, min(sh["end"], max(t + dur, t + 0.5))
            w = (tt >= a) & (tt < b)
            if w.any():
                return dict(src=sh["src"], crop=sh.get("crop"), start=a, end=b, t=tt[w], motion=mo[w], picked=True)
    sh = raw[0]  # shot was filtered out (dark/flat): still honour the pick
    tt = np.arange(t, t + dur, 1 / 6)
    return dict(src=sh["src"], crop=sh.get("crop"), start=t, end=t + dur, t=tt, motion=np.zeros(len(tt)), picked=True)


def cast(segs, pool, picks=None):
    """Story casting. Build = calm character moments from the opening of the fight; the main part walks the
    fight in chronological buckets (best moment per bucket) so it builds and ends with the finish.
    A curated shot list (picks = {"build": [t..], "main": [t..]}) overrides the automatic choice in order."""
    raw = pool
    pool = sub_shots(pool)
    mot = np.array([p["peak"] for p in pool]); sat = np.array([p["sat"] for p in pool])
    mot_n = mot / (mot.max() or 1); sat_n = sat / (sat.max() or 1)
    build = [s for s in segs if s["kind"] == "build"]
    main = [s for s in segs if s["kind"] != "build"]
    t0 = min(p["start"] for p in pool); t1 = max(p["end"] for p in pool)
    pos = np.array([(p["start"] - t0) / (t1 - t0) for p in pool])
    used = set()

    def best(mask, score):
        idx = [i for i in np.argsort(-score) if mask[i] and i not in used]
        if not idx:
            idx = [i for i in np.argsort(-score) if i not in used] or [0]
        used.add(idx[0]); return pool[idx[0]]

    # v3 casting (preferred by the user): drop = hardest colourful hit, build = calm colourful moments,
    # the rest = top-action moments played in source order
    drop_shot = [best(np.ones(len(pool), bool), mot_n * (0.5 + sat_n))]
    b_auto = sorted((best(np.ones(len(pool), bool), sat_n * 1.2 - mot_n) for _ in build), key=lambda p: p["start"])
    rest = [best(np.ones(len(pool), bool), mot_n + 0.4 * sat_n) for _ in range(max(len(main) - 1, 0))]
    m_auto = drop_shot + sorted(rest, key=lambda p: (p["src"], p["start"]))
    picks = picks or {}
    for k, segs_k in (("build", build), ("main", main)):
        if k in picks and len(picks[k]) != len(segs_k):
            print(f"WARNING: picks[{k!r}] has {len(picks[k])} shots, the song needs {len(segs_k)} (rest auto-filled)")
    b_pick = [moment_at(raw, t) for t in picks.get("build", [])]
    m_pick = [moment_at(raw, t) for t in picks.get("main", [])]
    for s, p in zip(build, b_pick + b_auto[len(b_pick):]):
        s["shot"] = p
    for s, p in zip(main, m_pick + m_auto[len(m_pick):]):
        s["shot"] = p


# ------------------------------------------------------------------ speed ramps
def speed_curve(kind, n):
    u = (np.arange(n) + 0.5) / n
    if kind in ("build", "end"):
        return np.full(n, 0.5)
    if kind == "velocity":
        return 0.28 + 2.6 * u ** 2.6  # hold the impact in slow-mo, then whip into the next beat
    if kind == "reveal":
        return np.full(n, 0.7)
    return np.full(n, 1.0)


# ------------------------------------------------------------------ source decode / interpolation / tracking
def probe(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                          "stream=width,height,r_frame_rate", "-of", "json", path], capture_output=True, text=True).stdout
    st = json.loads(out)["streams"][0]
    n, d = st["r_frame_rate"].split("/")
    return int(st["width"]), int(st["height"]), float(n) / float(d)


def decode(path, crop, t0, dur, w, h, fps):
    vf = ",".join(([crop] if crop else []) + [f"scale={w}:{h}:flags=lanczos"])
    raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{max(t0, 0):.3f}", "-t", f"{dur:.3f}", "-i", path,
                          "-map", "0:v:0", "-vf", vf, "-f", "rawvideo", "-pix_fmt", "bgr24", "-"],
                         capture_output=True, check=True).stdout
    fr = np.frombuffer(raw, np.uint8)
    k = len(fr) // (w * h * 3)
    return fr[: k * w * h * 3].reshape(k, h, w, 3)


_dis = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_FAST)


_grids = {}


def _grid(w, h):
    if (w, h) not in _grids:
        _grids[(w, h)] = np.meshgrid(np.arange(w, dtype=np.float32), np.arange(h, dtype=np.float32))
    return _grids[(w, h)]


def interp(a, b, x):
    """Optical-flow in-between frame (Twixtor-style smooth slow-mo)."""
    if x < 0.08:
        return a
    if x > 0.92:
        return b
    x = float(x)
    h, w = a.shape[:2]
    sa, sb = (cv2.cvtColor(cv2.resize(f, (w // 2, h // 2)), cv2.COLOR_BGR2GRAY) for f in (a, b))
    flow = cv2.resize(_dis.calc(sa, sb, None), (w, h)) * 2
    gx, gy = _grid(w, h)
    wa = cv2.remap(a, gx - x * flow[..., 0], gy - x * flow[..., 1], cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    wb = cv2.remap(b, gx + (1 - x) * flow[..., 0], gy + (1 - x) * flow[..., 1], cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    return cv2.addWeighted(wa, 1 - x, wb, x, 0)


def track(frames, follow=0.8):
    """Subject centre per frame: colour-contrast saliency + motion, smoothed like a camera operator."""
    cs, prev = [], None
    for f in frames:
        sm = cv2.resize(f, (160, 90), interpolation=cv2.INTER_AREA)
        lab = cv2.cvtColor(sm, cv2.COLOR_BGR2LAB).astype(np.float32)
        sal = np.linalg.norm(lab - lab.reshape(-1, 3).mean(0), axis=2)
        g = lab[..., 0]
        if prev is not None:
            sal += 2.0 * np.abs(g - prev)
        prev = g
        sal = cv2.GaussianBlur(sal, (0, 0), 6) ** 2
        tot = sal.sum() + 1e-6
        ys, xs = np.mgrid[0:90, 0:160]
        cs.append(((sal * xs).sum() / tot / 160, (sal * ys).sum() / tot / 90))
    cs = np.array(cs) if cs else np.array([[0.5, 0.5]])
    for d in (1, -1):  # forward + backward smoothing = no lag
        for i in range(1, len(cs)) if d == 1 else range(len(cs) - 2, -1, -1):
            cs[i] = cs[i - d] * 0.85 + cs[i] * 0.15
    return 0.5 + (cs - 0.5) * follow  # keep a little bias to centre


# ------------------------------------------------------------------ look
class Look:
    def __init__(self, W, H, accent_hue):
        self.W, self.H, self.hue = W, H, accent_hue
        x = np.arange(256) / 255.0
        y = x ** 1.25  # deeper mids
        y = y * y * (3 - 2 * y) * 0.55 + y * 0.45  # S-curve contrast
        y = np.clip((y - 0.03) / 0.97, 0, 1) * 0.94  # crushed blacks, highlights roll off below pure white
        self.lut = (y * 255).astype(np.uint8)
        yy, xx = np.mgrid[0:H, 0:W]
        r = np.sqrt(((xx - W / 2) / (W / 2)) ** 2 + ((yy - H / 2) / (H / 2)) ** 2)
        v = np.clip(1.15 - 0.42 * r ** 2, 0.45, 1.0)
        self.vig = cv2.merge([(v * 255).astype(np.uint8)] * 3)
        rng = np.random.default_rng(1)
        self.grain = [cv2.merge([rng.normal(128, 22, (H // 2, W // 2)).clip(0, 255).astype(np.uint8)] * 3) for _ in range(6)]
        self.white = np.full((H, W, 3), 255, np.uint8)

    def grade(self, img, mode):
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
        h, s, v = cv2.split(hsv)
        dh = np.minimum(np.abs(h.astype(np.int16) - self.hue), 180 - np.abs(h.astype(np.int16) - self.hue))
        acc = (dh < 14) & (s > 50)
        skin = 4 <= self.hue <= 28  # gold/orange accent = skin tone: selective colour would paint faces
        boost = 9 if skin else 12  # accent saturation x boost/8
        if mode == "build" and skin:  # clean black-and-white build-up
            s = s // 7
        elif mode == "build":  # monochrome world, only the accent colour survives
            s = np.where(acc, np.minimum(s.astype(np.uint16) * 3 // 2, 255), s // 6).astype(np.uint8)
        else:
            s = np.where(acc, np.minimum(s.astype(np.uint16) * boost // 8, 255), np.minimum(s.astype(np.uint16) * 6 // 5, 255)).astype(np.uint8)
        img = cv2.cvtColor(cv2.merge([h, s, v]), cv2.COLOR_HSV2BGR)
        return cv2.LUT(img, self.lut)

    def glow(self, img, k):
        sm = cv2.resize(img, (self.W // 6, self.H // 6), interpolation=cv2.INTER_AREA)
        sm = cv2.subtract(sm, np.full_like(sm, 185))
        sm = cv2.GaussianBlur(sm, (0, 0), 7)
        return cv2.add(img, cv2.convertScaleAbs(cv2.resize(sm, (self.W, self.H)), alpha=k))

    def finish(self, img, f):
        img = cv2.multiply(img, self.vig, scale=1 / 255)
        g = cv2.resize(self.grain[f % 6], (self.W, self.H), interpolation=cv2.INTER_NEAREST)
        return cv2.addWeighted(img, 1.0, g, 0.07, -0.07 * 128)


def zoom_blur(img, a):
    H, W = img.shape[:2]
    acc = img.astype(np.float32)
    for k in (1, 2, 3, 4):
        M = cv2.getRotationMatrix2D((W / 2, H / 2), 0, 1 + a * k / 4)
        acc += cv2.warpAffine(img, M, (W, H), borderMode=cv2.BORDER_REFLECT)
    return (acc / 5).astype(np.uint8)


def rgb_split(img, k):
    b, g, r = cv2.split(img)
    return cv2.merge([np.roll(b, -k, axis=1), g, np.roll(r, k, axis=1)])


def glitch(img, rnd):
    H = img.shape[0]
    out = img.copy()
    for _ in range(6):
        y = rnd.randrange(0, H - 40); hh = rnd.randrange(10, 60); dx = rnd.randrange(-80, 80)
        out[y:y + hh] = np.roll(img[y:y + hh], dx, axis=1)
    return out


# ------------------------------------------------------------------ transitions plan
def transitions(segs, fps, style="velocity"):
    """Per-frame extra effects around each cut. Restraint: not every effect on every cut.
    clean: only a soft zoom around each cut (the crossfade itself is done in the render loop)."""
    n = round(segs[-1]["t1"] * fps)
    fx = {k: np.zeros(n) for k in ("zoom", "zblur", "dx", "hblur", "flash", "rgb", "glitch", "rot")}
    whip = 1
    for j, s in enumerate(segs[1:], 1):
        c = round(s["t0"] * fps)
        k3 = max(2, round(0.1 * fps))
        if style == "clean":
            kinds = ["flash_soft", "zoom_soft"] if s["drop"] else ["zoom_soft"]
        elif s["drop"]:
            kinds = ["flash", "zoom", "rgb"]
        elif s["kind"] == "build":
            kinds = ["flash_soft", "zoom_soft"]
        elif s["bar"]:
            kinds = [["zoom"], ["whip"], ["spin"]][j % 3]
        elif s["kind"] == "hit":
            kinds = ["glitch"]
        else:
            kinds = ["rgb"] if j % 3 == 0 else []  # restraint: plain hard cuts on the beat too
        for kind in kinds:
            for d in range(k3):
                a, b = c - k3 + d, c + d  # outgoing frame, incoming frame
                ko, ki = (d + 1) / k3, 1 - d / k3
                if kind == "zoom":
                    if 0 <= a < n: fx["zoom"][a] = max(fx["zoom"][a], 0.5 * ko ** 2); fx["zblur"][a] = 0.22 * ko
                    if b < n: fx["zoom"][b] = max(fx["zoom"][b], 0.5 * ki ** 2); fx["zblur"][b] = 0.22 * ki
                elif kind == "zoom_soft":
                    if 0 <= a < n: fx["zoom"][a] = max(fx["zoom"][a], 0.15 * ko ** 2); fx["zblur"][a] = max(fx["zblur"][a], 0.08 * ko)
                    if b < n: fx["zoom"][b] = max(fx["zoom"][b], 0.15 * ki ** 2); fx["zblur"][b] = max(fx["zblur"][b], 0.08 * ki)
                elif kind == "spin":
                    if 0 <= a < n: fx["rot"][a] = whip * 25 * ko ** 2; fx["zoom"][a] = max(fx["zoom"][a], 0.25 * ko); fx["zblur"][a] = max(fx["zblur"][a], 0.15 * ko)
                    if b < n: fx["rot"][b] = -whip * 25 * ki ** 2; fx["zoom"][b] = max(fx["zoom"][b], 0.25 * ki); fx["zblur"][b] = max(fx["zblur"][b], 0.15 * ki)
                elif kind == "whip":
                    if 0 <= a < n: fx["dx"][a] = -whip * 0.6 * ko ** 2; fx["hblur"][a] = 140 * ko
                    if b < n: fx["dx"][b] = whip * 0.6 * ki ** 2; fx["hblur"][b] = 140 * ki
                elif kind in ("flash", "flash_soft") and b < n:
                    fx["flash"][b] = max(fx["flash"][b], (1.0 if kind == "flash" else 0.35) * ki ** 1.5)
                elif kind == "rgb" and b < n:
                    fx["rgb"][b] = max(fx["rgb"][b], 26 * ki)
                elif kind == "glitch" and b < n:
                    fx["glitch"][b] = 1; fx["rgb"][b] = max(fx["rgb"][b], 18 * ki)
            if kind in ("whip", "spin"):
                whip = -whip
    return fx


# ------------------------------------------------------------------ outro
def ease_back(x):
    x = min(max(x, 0), 1); c = 1.7
    return 1 + (c + 1) * (x - 1) ** 3 + c * (x - 1) ** 2


def spotify_logo(d):
    im = Image.new("RGBA", (d, d), (0, 0, 0, 0))
    dr = ImageDraw.Draw(im)
    dr.ellipse((0, 0, d - 1, d - 1), fill=(30, 215, 96, 255))
    for i, (wf, y, th) in enumerate([(0.62, 0.36, 0.085), (0.52, 0.52, 0.07), (0.42, 0.66, 0.055)]):
        w = d * wf; cx = d * 0.5; h = w * 0.55
        box = (cx - w / 2, d * y, cx + w / 2, d * y + h)
        dr.arc(box, 200, 340, fill=(0, 0, 0, 255), width=max(2, int(d * th)))
    return im


def font(weight, size):
    return ImageFont.truetype(FONT.format(weight), size)


class Outro:
    def __init__(self, W, H, cover, logo, title, artists, accent_bgr):
        self.W, self.H = W, H
        self.cover = Image.open(cover).convert("RGB")
        land = W / H > 1.25  # wide: cover left, text right; square/vertical: stacked
        self.cs = int(H * 0.72) if land else int(min(W * 0.72, H * 0.36))
        bg = self.cover.resize((max(W, H), max(W, H)), Image.LANCZOS).filter(ImageFilter.GaussianBlur(45))
        bg = bg.crop(((bg.width - W) // 2, (bg.height - H) // 2, (bg.width - W) // 2 + W, (bg.height - H) // 2 + H))
        self.bg = Image.eval(bg, lambda p: int(p * 0.38))
        mask = Image.new("L", (self.cs, self.cs), 0)
        ImageDraw.Draw(mask).rounded_rectangle((0, 0, self.cs - 1, self.cs - 1), radius=self.cs // 18, fill=255)
        self.card = self.cover.resize((self.cs, self.cs), Image.LANCZOS); self.card.putalpha(mask)
        g = Image.new("RGBA", (int(self.cs * 1.5), int(self.cs * 1.5)), (0, 0, 0, 0))
        acc = tuple(int(c) for c in accent_bgr[::-1])
        ImageDraw.Draw(g).rounded_rectangle((self.cs * 0.25, self.cs * 0.25, self.cs * 1.25, self.cs * 1.25), radius=self.cs // 10, fill=acc + (200,))
        self.halo = g.filter(ImageFilter.GaussianBlur(self.cs // 9))
        lg = Image.open(logo).convert("RGBA"); ls = int(min(W, H) * (0.16 if land else 0.1))
        self.logo = lg.resize((ls, ls), Image.LANCZOS)
        self.land, self.title, self.artists, self.acc = land, title.upper(), artists, acc
        self.sp = spotify_logo(int(min(W, H) * (0.1 if land else 0.075)))

    def text_img(self, txt, weight, size, maxw, fill):
        f = font(weight, size)
        while f.getlength(txt) > maxw and size > 20:
            size -= 4; f = font(weight, size)
        bb = f.getbbox(txt)
        im = Image.new("RGBA", (bb[2] + 8, bb[3] + 12), (0, 0, 0, 0))
        ImageDraw.Draw(im).text((4, 2), txt, font=f, fill=fill)
        return im

    def paste(self, base, im, x, y, alpha):
        if alpha <= 0:
            return
        if alpha < 1:
            im = im.copy(); im.putalpha(im.getchannel("A").point(lambda p: int(p * alpha)))
        base.alpha_composite(im, (int(x), int(y)))

    def frame(self, t, beat_pulse):
        W, H = self.W, self.H
        z = 1 + 0.05 * t / OUTRO
        bg = self.bg.resize((int(W * z), int(H * z))).crop((int(W * (z - 1) / 2), int(H * (z - 1) / 2), int(W * (z - 1) / 2) + W, int(H * (z - 1) / 2) + H)).convert("RGBA")
        sc = max(ease_back(t / 0.45), 0.02) * (1 + 0.03 * beat_pulse)
        cs = max(4, int(self.cs * sc))
        colx = W * 0.53 if self.land else W * 0.08
        colw = W * 0.43 if self.land else W * 0.84
        fs = (H * 0.05, H * 0.12, H * 0.06) if self.land else (W * 0.038, W * 0.085, W * 0.048)
        texts = [
            (0.40, self.text_img("NEW RELEASE", "Bold", int(fs[0]), colw, self.acc + (255,))),
            (0.50, self.text_img(self.title, "Black", int(fs[1]), colw, (255, 255, 255, 255))),
            (0.62, self.text_img(self.artists, "Medium", int(fs[2]), colw, (220, 220, 220, 255))),
        ]
        gap = H * 0.02
        if self.land:
            cx, cy = W * 0.29, H * 0.5
            items, y = [(0.25, self.logo)] + texts, H * 0.17
        else:  # stack logo / cover / text / pill, centred vertically
            block = self.logo.height + self.cs + sum(im.height for _, im in texts) + self.sp.height * 1.5 + gap * 8
            y0 = (H - block) / 2
            k = min(max((t - 0.25) / 0.3, 0), 1)
            self.paste(bg, self.logo, (W - self.logo.width) / 2, y0, 1 - (1 - k) ** 3)
            cx, cy = W * 0.5, y0 + self.logo.height + gap * 2 + self.cs / 2
            items, y = texts, cy + self.cs / 2 + gap * 2.5
        halo = self.halo.resize((int(self.halo.width * sc), int(self.halo.height * sc)))
        self.paste(bg, halo, cx - halo.width / 2, cy - halo.height / 2, min(1, t / 0.4) * (0.75 + 0.25 * beat_pulse))
        card = self.card.resize((cs, cs)).rotate(-6 * (1 - min(t / 0.45, 1)), expand=True, resample=Image.BICUBIC)
        self.paste(bg, card, cx - card.width / 2, cy - card.height / 2, min(1, t / 0.15))
        for t0, im in items:
            k = min(max((t - t0) / 0.3, 0), 1); e = 1 - (1 - k) ** 3
            x = colx if self.land else (W - im.width) / 2
            self.paste(bg, im, x, y + 40 * (1 - e), e)
            y += im.height + gap
        # Spotify pill
        k = min(max((t - 0.8) / 0.3, 0), 1); e = 1 - (1 - k) ** 3
        lab = self.text_img("Listen on Spotify", "Bold", int(self.sp.height * 0.55), colw, (255, 255, 255, 255))
        pw, ph = self.sp.width + lab.width + self.sp.height * 0.9, self.sp.height * 1.5
        pill = Image.new("RGBA", (int(pw), int(ph)), (0, 0, 0, 0))
        ImageDraw.Draw(pill).rounded_rectangle((0, 0, pw - 1, ph - 1), radius=int(ph / 2), fill=(0, 0, 0, 190), outline=(30, 215, 96, 255), width=3)
        pill.alpha_composite(self.sp, (int(ph * 0.25), int((ph - self.sp.height) / 2)))
        pill.alpha_composite(lab, (int(ph * 0.25 + self.sp.width + ph * 0.2), int((ph - lab.height) / 2)))
        x = colx if self.land else (W - pw) / 2
        self.paste(bg, pill, x, y + H * 0.02 + 40 * (1 - e), e)
        return cv2.cvtColor(np.array(bg.convert("RGB")), cv2.COLOR_RGB2BGR)


# ------------------------------------------------------------------ main render
def accent_of(cover):
    hsv = cv2.cvtColor(cv2.imread(cover), cv2.COLOR_BGR2HSV)
    m = (hsv[..., 1] > 110) & (hsv[..., 2] > 70)
    h = hsv[..., 0][m].astype(int) if m.any() else np.array([0])
    hue = int(np.median(np.where(h > 90, h - 180, h))) % 180  # circular-ish median for reds
    bgr = cv2.cvtColor(np.uint8([[[hue, 230, 255]]]), cv2.COLOR_HSV2BGR)[0, 0]
    return hue, bgr


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--song", required=True); ap.add_argument("--clips", nargs="+", required=True)
    ap.add_argument("--cover", required=True); ap.add_argument("--title", required=True); ap.add_argument("--artists", required=True)
    ap.add_argument("--length", type=float, default=18); ap.add_argument("--start", type=float)
    ap.add_argument("--aspect", choices=["source"] + list(ASPECTS), default="source",
                    help="source (default, preferred) keeps the original frame; 4:5 / 1:1 / 9:16 crop with subject tracking")
    ap.add_argument("--picks", help='curated shot list JSON {"build": [src_s..], "main": [src_s..]}: story order')
    ap.add_argument("--style", choices=["velocity", "clean"], default="velocity",
                    help="velocity: fast anime/action cuts + hard transitions; clean: 2-beat shots, real speed, crossfades (tricks, real footage)")
    ap.add_argument("--plan-only", action="store_true", help="print how many build/main shots the song needs and stop")
    ap.add_argument("--lyrics", action="store_true", help="invisible lyrics: each sung word shows the scene in flipped colour")
    ap.add_argument("--fps", type=int, default=60)
    ap.add_argument("--range", nargs=2, type=float, help="render only this part of the timeline (preview)")
    ap.add_argument("--seed", type=int, default=0); ap.add_argument("--out", required=True)
    a = ap.parse_args()
    rnd = random.Random(a.seed)

    files = []
    for c in a.clips:
        files += sorted(f for f in glob.glob(os.path.join(c, "*")) if f.lower().endswith(VIDEO_EXT)) if os.path.isdir(c) else [c]
    if a.start is None:
        start, drop = pick_window(a.song, a.length)
    else:
        start, drop = a.start, a.length * 0.3
    m = music.analyze(a.song, a.length, start)
    drop = min(m["beats"], key=lambda b: abs(b - drop)) if m["beats"] else drop
    segs = storyboard(m, drop, a.style)
    pool = [s for f in files for s in music.cached(f, "shots4", lambda f=f: shotmod.analyze(f))]
    if a.plan_only:
        nb = sum(s["kind"] == "build" for s in segs)
        print(f"window {start:.2f}s, drop at {drop:.2f}s: {nb} build shots, {len(segs) - nb} main shots (main[0] = drop)")
        return
    cast(segs, pool, json.load(open(a.picks)) if a.picks else None)
    sw, sh, sfps = probe(files[0])
    crop = pool[0].get("crop")
    if crop:
        cw, chh = map(int, crop.split("=")[1].split(":")[:2]); sw, sh = cw, chh
    W, H = (sw - sw % 2, sh - sh % 2) if a.aspect == "source" else ASPECTS[a.aspect]
    SW, SH = sw - sw % 2, sh - sh % 2  # decode at native size: one resample only, in the camera warp
    base = max(W / SW, H / SH)  # source px -> output px for a frame-filling crop
    narrow = W / H < SW / SH * 0.85  # cropping a lot: follow the subject harder
    words = []
    if a.lyrics:
        words = music.cached(a.song, f"words_{start:.2f}_{a.length}", lambda: music.words(a.song, start, m["length"]))
        for w, nx in zip(words, words[1:] + [[1e9]]):
            w[1] = min(w[1], nx[0])  # one word at a time
    masks = {}
    fps = a.fps
    hue, acc_bgr = accent_of(a.cover)
    look = Look(W, H, hue)
    fx = transitions(segs, fps, a.style)
    clean = a.style == "clean"
    XF = round(0.22 * fps) if clean else 0  # crossfade length
    logo = cv2.imread(LOGO, cv2.IMREAD_UNCHANGED)
    outro = Outro(W, H, a.cover, LOGO, a.title, a.artists, acc_bgr)
    body_n = round(m["length"] * fps)
    total_n = body_n + round(OUTRO * fps)
    r0, r1 = (round(a.range[0] * fps), round(a.range[1] * fps)) if a.range else (0, total_n)
    print(f"window {start:.2f}s drop at {drop:.2f}s, {len(segs)} shots, {W}x{H}@{fps}, rendering frames {r0}-{r1}")

    enc = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{W}x{H}", "-r", str(fps), "-i", "-",
                            "-ss", f"{start + r0 / fps:.3f}", "-t", f"{(r1 - r0) / fps:.3f}", "-i", a.song,
                            "-map", "0:v", "-map", "1:a", "-af", f"afade=t=out:st={max((r1 - r0) / fps - (0.9 if r1 == total_n else 0.05), 0):.3f}:d={0.9 if r1 == total_n else 0.05}",
                            "-c:v", "libx264", "-preset", "slow", "-crf", "14", "-profile:v", "high", "-pix_fmt", "yuv420p",
                            "-c:a", "aac", "-b:a", "320k", "-movflags", "+faststart", "-shortest", a.out], stdin=subprocess.PIPE)
    lg_h = int(min(W, H) * 0.09)
    small_logo = cv2.resize(logo, (lg_h, lg_h), interpolation=cv2.INTER_AREA)
    beats_all = np.array(m["beats"])
    prev_tail = []
    for si, s in enumerate(segs):
        n0, n1 = round(s["t0"] * fps), round(s["t1"] * fps)
        if n1 <= r0 or n0 >= r1:
            prev_tail = []
            continue
        n = n1 - n0
        nxt = segs[si + 1] if si + 1 < len(segs) else None
        xf = XF if nxt and not nxt["drop"] else 0  # the drop stays a hard cut on the beat
        v = speed_curve(s["kind"], n)
        v = np.concatenate([v, np.full(xf, v[-1])])  # keep playing under the next shot's crossfade
        src_t = np.concatenate([[0], np.cumsum(v)])[:-1] / fps  # source seconds from in-point
        span = src_t[-1] + v[-1] / fps + 0.1
        shot = s["shot"]
        L = shot["end"] - shot["start"]
        if span > L:  # shot too short for this ramp: stretch slower instead of running out
            src_t *= (L - 0.1) / span; v = v * (L - 0.1) / span; span = L
        if s["kind"] == "build":
            src_in = shot["start"]
        elif shot.get("picked"):  # curated: start exactly on the chosen frame
            src_in = max(shot["start"], min(shot["start"] + 0.1, shot["end"] - span))
        else:  # put the hardest motion right on the cut
            pk = float(shot["t"][int(np.argmax(shot["motion"]))])
            src_in = min(max(shot["start"], pk - 0.08), shot["end"] - span)
        frames = decode(shot["src"], shot.get("crop"), src_in, span + 2 / sfps, SW, SH, sfps)
        if len(frames) == 0:
            continue
        centres = track(frames, 0.95 if narrow else 0.8)
        rot_sign = rnd.choice([-1, 1])
        ph = [rnd.uniform(0, 6.28) for _ in range(4)]
        tail = []
        for k in range(n + xf):
            f = n0 + k
            if f < r0 or f >= r1:
                continue
            u = k / max(n - 1, 1)
            pos = src_t[k] * sfps
            i0 = min(int(pos), len(frames) - 1); i1 = min(i0 + 1, len(frames) - 1)
            step = v[k] * sfps / fps  # source frames per output frame
            if step > 1.6:  # fast: real motion blur from the frames the shutter would see
                a0 = i0; a1 = min(len(frames), i0 + int(round(step)))
                img = np.mean(frames[a0:a1], axis=0).astype(np.uint8) if a1 - a0 > 1 else frames[i0]
            elif step < 0.9 and i1 != i0:
                img = interp(frames[i0], frames[i1], pos - int(pos))
            else:
                img = frames[i0]
            # --- virtual camera
            cx, cy = centres[min(i0, len(centres) - 1)]
            if s["kind"] in ("build", "end"):
                zoom = 1.04 + 0.12 * u; rot = (0 if clean else 1.2) * rot_sign * u; shake = 0 if clean else 3
            elif clean:  # steady camera: the viewer must see the trick
                zoom = 1.04 + 0.05 * u + (0.1 * math.exp(-k / (0.25 * fps)) if s["drop"] else 0)
                rot = 0; shake = 4 * math.exp(-k / (0.2 * fps)) if s["drop"] else 0
            else:
                punch = (0.32 if s["drop"] else 0.14 if s["kind"] == "velocity" else 0.1) * math.exp(-k / (0.12 * fps))
                zoom = 1.08 + punch; rot = rot_sign * (3.5 if s["drop"] else 1.8) * math.exp(-k / (0.1 * fps))
                shake = (34 if s["drop"] else 14) * (0.35 + math.exp(-k / (0.15 * fps)))
            zoom *= 1 + fx["zoom"][f]
            rot += fx["rot"][f]
            tt = f / fps
            if s["kind"] != "build" and len(beats_all):  # beat zoom: every beat after the drop kicks the camera
                lb = beats_all[beats_all <= tt + 1e-3]
                if len(lb) and lb[-1] >= drop - 0.01:
                    zoom *= 1 + (0.012 if clean else 0.045) * math.exp(-(tt - lb[-1]) * 14)
            dx = shake * (math.sin(tt * 37 + ph[0]) + 0.5 * math.sin(tt * 71 + ph[1])) + fx["dx"][f] * W
            dy = shake * (math.sin(tt * 41 + ph[2]) + 0.5 * math.sin(tt * 67 + ph[3]))
            scale = base * zoom
            hw, hh = W / 2 / scale, H / 2 / scale
            px = min(max(cx * SW, hw), SW - hw); py = min(max(cy * SH, hh), SH - hh)
            M = cv2.getRotationMatrix2D((px, py), rot, scale)
            M[0, 2] += W / 2 + dx - px; M[1, 2] += H / 2 + dy - py
            img = cv2.warpAffine(img, M, (W, H), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REFLECT)
            if scale > 1.15:  # upscaled crop: restore line sharpness (anime holds up well)
                img = cv2.addWeighted(img, 1.6, cv2.GaussianBlur(img, (0, 0), 1.4), -0.6, 0)
            # --- transitions + look
            if fx["zblur"][f] > 0.01: img = zoom_blur(img, fx["zblur"][f])
            if fx["hblur"][f] > 2: img = cv2.blur(img, (int(fx["hblur"][f]) | 1, 1))
            img = look.grade(img, "build" if s["kind"] == "build" else "main")
            if k >= n:  # tail: shown under the next shot's crossfade, graded as this shot
                img = look.glow(img, 0.5 if s["kind"] == "build" else 0.8)
                tail.append(img)
                continue
            img = look.glow(img, 0.5 if s["kind"] == "build" else 0.8)
            if fx["glitch"][f]: img = glitch(img, rnd)
            if fx["rgb"][f] > 1: img = rgb_split(img, int(fx["rgb"][f]))
            if fx["flash"][f] > 0.01: img = cv2.addWeighted(img, 1 - fx["flash"][f], look.white, fx["flash"][f], 0)
            if k < len(prev_tail):  # smooth crossfade from the previous shot
                al = (k + 1) / (len(prev_tail) + 1); al = al * al * (3 - 2 * al)
                img = cv2.addWeighted(prev_tail[k], 1 - al, img, al, 0)
            img = look.finish(img, f)
            wd = next((w for w in words if w[0] <= tt < w[1]), None)
            if wd:
                img = invisible_word(img, wd[2], masks)
            # --- branding: logo slam at the start, small bug in the corner after
            if f < 0.7 * fps:
                kk = f / (0.7 * fps); size = int(min(W, H) * (0.42 - 0.08 * kk))
                big = cv2.resize(logo, (size, size), interpolation=cv2.INTER_AREA)
                img = cv2.convertScaleAbs(img, alpha=0.45 + 0.55 * kk)
                img = overlay(img, big, (W - size) // 2, (H - size) // 2, (1 - kk ** 3))
            else:
                img = overlay(img, small_logo, W - lg_h - int(min(W, H) * 0.04), int(min(W, H) * 0.04), 0.85)
            enc.stdin.write(img.tobytes())
        prev_tail = tail
    for f in range(max(body_n, r0), min(total_n, r1)):
        t = (f - body_n) / fps
        bt = start + m["length"] + t - start  # pulse with the song's beat grid continuing past the body
        period = 60 / max(m["tempo"], 1)
        pulse = math.exp(-((bt - beats_all[0]) % period) * 8) if len(beats_all) else 0
        img = outro.frame(t, pulse)
        if t < 0.12:
            img = cv2.addWeighted(img, t / 0.12, look.white, 1 - t / 0.12, 0)
        enc.stdin.write(img.tobytes())
    enc.stdin.close(); enc.wait()
    json.dump(dict(start=start, drop=drop, length=m["length"], segments=[{k: v for k, v in s.items() if k != "shot"} | {"src_start": s["shot"]["start"]} for s in segs]),
              open(a.out.rsplit(".", 1)[0] + "_plan.json", "w"), indent=1)
    print("done", a.out)


def invisible_word(img, word, cache):
    """Invisible lyrics: no drawn text, the scene inside the letters flips colour at full strength."""
    H, W = img.shape[:2]
    if word not in cache:
        txt = word.upper(); size = int(min(W, H) * 0.3)
        f = font("Black", size)
        while f.getlength(txt) > W * 0.86 and size > 30:
            size -= 6; f = font("Black", size)
        m = Image.new("L", (W, H), 0)
        bb = f.getbbox(txt)
        ImageDraw.Draw(m).text(((W - bb[2] - bb[0]) / 2, (H - bb[3] - bb[1]) / 2), txt, font=f, fill=255)
        cache[word] = np.array(m) > 127
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    hsv[..., 0] = (hsv[..., 0].astype(np.int16) + 90) % 180
    hsv[..., 1] = np.minimum(hsv[..., 1].astype(np.uint16) * 8 // 5, 255)
    flip = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)
    flip = cv2.LUT(flip, (255 * (np.arange(256) / 255) ** (1 / 1.9)).astype(np.uint8))  # lift shadows so dark scenes read
    img[cache[word]] = flip[cache[word]]
    return img


def overlay(img, rgba, x, y, alpha):
    h, w = rgba.shape[:2]
    if alpha <= 0 or x < 0 or y < 0 or y + h > img.shape[0] or x + w > img.shape[1]:
        return img
    roi = img[y:y + h, x:x + w].astype(np.float32)
    al = rgba[..., 3:4].astype(np.float32) / 255 * alpha
    img[y:y + h, x:x + w] = (roi * (1 - al) + rgba[..., :3].astype(np.float32) * al).astype(np.uint8)
    return img


if __name__ == "__main__":
    main()
