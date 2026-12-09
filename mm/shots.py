"""Footage analysis: split clips into shots and score how much each moment moves."""
import cv2
import numpy as np
from scenedetect import detect, ContentDetector

STEP = 1 / 6  # motion sample spacing, seconds


def analyze(path, trim_end=0.0):
    cap = cv2.VideoCapture(path)
    fps = cap.get(cv2.CAP_PROP_FPS) or 30
    n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    dur = n / fps - trim_end
    every = max(1, round(fps * STEP))
    t, mot, bri, prev, i = [], [], [], None, 0
    while True:
        ok = cap.grab()
        if not ok or i / fps > dur:
            break
        if i % every == 0:
            _, f = cap.retrieve()
            g = cv2.cvtColor(cv2.resize(f, (96, 54)), cv2.COLOR_BGR2GRAY).astype(np.float32)
            mot.append(0.0 if prev is None else float(np.abs(g - prev).mean()))
            bri.append(float(g.mean()))
            t.append(i / fps)
            prev = g
        i += 1
    cap.release()
    t, mot, bri = np.array(t), np.array(mot), np.array(bri)

    cuts = [s[0].get_seconds() for s in detect(path, ContentDetector(threshold=27), show_progress=False)[1:]]
    bounds = [0.0] + [c for c in cuts if c < dur] + [dur]
    shots = []
    for a, b in zip(bounds, bounds[1:]):
        a2, b2 = a + 0.05, b - 0.05  # keep away from the cut itself
        w = (t >= a2) & (t < b2)
        if b2 - a2 < 0.35 or not w.any():
            continue
        if bri[w].mean() < 18:  # black / end card
            continue
        m = mot[w].copy()
        m[0] = m[1] if len(m) > 1 else m[0]  # first sample has no previous frame
        shots.append(dict(src=path, start=float(a2), end=float(b2), t=[float(x) for x in t[w]],
                          motion=[float(x) for x in m], mean=float(m.mean())))
    return shots
