"""Footage analysis: split clips into shots and score how much each moment moves."""
import cv2
import numpy as np
from scenedetect import detect, ContentDetector

STEP = 1 / 6  # motion sample spacing, seconds


def cropdetect(path, dur):
    """Black bars (letterbox / pillarbox) to remove, as an ffmpeg crop string, or None."""
    import subprocess, re
    found = []
    for ss in (dur * 0.25, dur * 0.5, dur * 0.75):
        err = subprocess.run(["ffmpeg", "-ss", f"{ss:.2f}", "-t", "2", "-i", path, "-vf", "cropdetect=24:2:0",
                              "-an", "-f", "null", "-"], capture_output=True, text=True).stderr
        found += re.findall(r"crop=(\d+):(\d+):(\d+):(\d+)", err)
    if not found:
        return None
    # widest area seen, so a dark scene never crops real picture
    w = max(int(c[0]) for c in found); h = max(int(c[1]) for c in found)
    x = min(int(c[2]) for c in found); y = min(int(c[3]) for c in found)
    return f"crop={w}:{h}:{x}:{y}"


def analyze(path, trim_end=0.0):
    cap = cv2.VideoCapture(path)
    fps = cap.get(cv2.CAP_PROP_FPS) or 30
    n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    dur = n / fps - trim_end
    every = max(1, round(fps * STEP))
    t, mot, bri, flat, sat, prev, i = [], [], [], [], [], None, 0
    while True:
        ok = cap.grab()
        if not ok or i / fps > dur:
            break
        if i % every == 0:
            _, f = cap.retrieve()
            g = cv2.cvtColor(cv2.resize(f, (96, 54)), cv2.COLOR_BGR2GRAY).astype(np.float32)
            mot.append(0.0 if prev is None else float(np.abs(g - prev).mean()))
            bri.append(float(g.mean()))
            flat.append(float(g.std()))
            sat.append(float(cv2.cvtColor(cv2.resize(f, (96, 54)), cv2.COLOR_BGR2HSV)[..., 1].mean()))
            t.append(i / fps)
            prev = g
        i += 1
    cap.release()
    t, mot, bri, flat, sat = np.array(t), np.array(mot), np.array(bri), np.array(flat), np.array(sat)

    cuts = [s[0].get_seconds() for s in detect(path, ContentDetector(threshold=27), show_progress=False)[1:]]
    bounds = [0.0] + [c for c in cuts if c < dur] + [dur]
    crop = cropdetect(path, dur)
    shots = []
    for a, b in zip(bounds, bounds[1:]):
        a2, b2 = a + 0.05, b - 0.05  # keep away from the cut itself
        w = (t >= a2) & (t < b2)
        if b2 - a2 < 0.35 or not w.any():
            continue
        if bri[w].min() < 30 or bri[w].mean() > 225 or flat[w].min() < 9:  # too dark, blank white or empty frame
            continue
        m = mot[w].copy()
        m[0] = m[1] if len(m) > 1 else m[0]  # first sample has no previous frame
        shots.append(dict(src=path, crop=crop, start=float(a2), end=float(b2), t=[float(x) for x in t[w]],
                          motion=[float(x) for x in m], mean=float(m.mean()),
                          sat=[float(x) for x in sat[w]]))
    return shots
