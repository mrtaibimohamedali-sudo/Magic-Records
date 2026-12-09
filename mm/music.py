"""Song analysis: beats, onsets, energy, best window, optional sung-word timing."""
import json, os
import numpy as np
import librosa

SR = 22050


def analyze(path, length=20.0, start=None):
    import subprocess  # decode with ffmpeg so mp3/m4a/wav/video all work
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-vn", "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"],
                         capture_output=True, check=True).stdout
    y, sr = np.frombuffer(raw, dtype=np.float32), SR
    dur = len(y) / sr
    tempo, beats = librosa.beat.beat_track(y=y, sr=sr, units="time")
    oenv = librosa.onset.onset_strength(y=y, sr=sr)
    onsets = librosa.onset.onset_detect(onset_envelope=oenv, sr=sr, units="time")
    ostr = oenv[librosa.time_to_frames(onsets, sr=sr)]
    ostr = ostr / (ostr.max() or 1)
    rms = librosa.feature.rms(y=y)[0]
    rt = librosa.times_like(rms, sr=sr)
    rms = np.convolve(rms, np.ones(20) / 20, mode="same")  # ~0.5 s smoothing
    rms = (rms - rms.min()) / (np.ptp(rms) or 1)
    length = min(length, dur)

    if start is None:
        # Best window: loud overall, with an energy jump ~30% in (build -> drop inside the edit).
        best, start = -1e9, 0.0
        for s in beats[::4]:
            if s + length > dur:
                break
            w = (rt >= s) & (rt < s + length)
            pivot = s + 0.3 * length
            pre, post = rms[w & (rt < pivot)], rms[w & (rt >= pivot)]
            if len(pre) == 0 or len(post) == 0:
                continue
            score = rms[w].mean() + 0.6 * (post.mean() - pre.mean())
            if score > best:
                best, start = score, float(s)

    end = start + length
    inb = beats[(beats >= start) & (beats < end)] - start
    # snap the end to the last beat so the edit ends on the grid
    if len(inb) > 4:
        length = float(inb[-1])
        inb = inb[:-1]
    m = (onsets >= start) & (onsets < start + length)
    w = (rt >= start) & (rt < start + length)
    return dict(
        path=path, tempo=float(np.atleast_1d(tempo)[0]), start=float(start), length=float(length),
        beats=[float(b) for b in inb],
        onsets=[[float(t - start), float(s)] for t, s in zip(onsets[m], ostr[m])],
        energy_t=[float(t - start) for t in rt[w][::5]], energy=[float(e) for e in rms[w][::5]],
    )


def energy_at(m, t):
    return float(np.interp(t, m["energy_t"], m["energy"]))


def words(path, start, length, model="small"):
    """Sung-word timestamps for lyric edits (relative to window start)."""
    os.environ.setdefault("HF_HUB_DISABLE_XET", "1")  # plain HTTPS download, works through the proxy
    from faster_whisper import WhisperModel
    import subprocess
    # pass raw samples: avoids faster-whisper's own file decoder (PyAV version clashes)
    raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", str(start), "-t", str(length), "-i", path,
                          "-vn", "-ac", "1", "-ar", "16000", "-f", "f32le", "-"], capture_output=True, check=True).stdout
    segs, _ = WhisperModel(model, device="cpu", compute_type="int8").transcribe(
        np.frombuffer(raw, dtype=np.float32).copy(), word_timestamps=True, vad_filter=False)
    out = []
    for s in segs:
        for w in s.words or []:
            t = w.word.strip().strip(",.!?¿¡\"")
            if t:
                out.append([float(w.start), float(w.end), t])
    return out


def cached(path, key, fn):
    c = f"{path}.{key}.json"
    if os.path.exists(c) and os.path.getmtime(c) > os.path.getmtime(path):
        return json.load(open(c))
    r = fn()
    json.dump(r, open(c, "w"))
    return r
