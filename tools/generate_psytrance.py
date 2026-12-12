# -*- coding: utf-8 -*-
"""
Процедурный генератор музыки в стиле психоделик-транс (psytrance) для ETS.

Все 12 треков из пулов AudioManager синтезируются с нуля на numpy (бочка, катящийся бас
K-B-B-B с сайдчейном, кислотный лид через резонансный фильтр, хэты, клэпы, пэды, FM-арпеджио,
райзеры/даунлифтеры, пинг-понг дилей и ревер) и кодируются ffmpeg в Ogg Vorbis
(44.1 кГц, стерео, -q:a 5). Результат детерминирован: у каждого трека свой seed, тональность,
лад и темп — таблица TRACKS ниже. Хочешь другой рифф — поменяй seed; другой характер
пула — правь STYLES.

Как перегенерировать (из корня репозитория, нужны Python 3 + numpy и ffmpeg в PATH):

    python tools/generate_psytrance.py                       # все 12 треков, .ogg пишутся поверх
    python tools/generate_psytrance.py --only MenuMusic EndGame_1
    python tools/generate_psytrance.py --jobs 2              # параллельно (~0.6 ГБ ОЗУ на процесс)
    python tools/generate_psytrance.py --out-dir C:/tmp/try  # пробный прогон мимо Assets
    python tools/generate_psytrance.py --list                # показать треки, темп и тональность

.ogg пишется рядом с прежним путём (Assets/Sound/Music/...), имя и .meta не меняются,
поэтому GUID и ссылки AudioManager в сцене остаются валидными — Unity просто
переимпортирует клип. Временные WAV в репозиторий не кладём (--wav-dir только для отладки).
Один трек считается ~1 минуту.
"""
from __future__ import annotations

import argparse
import math
import os
import re
import subprocess
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass

import numpy as np

SR = 44100
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TAIL_S = 1.2            # хвост ревера после последнего такта
FADE_IN_S = 0.2
FADE_OUT_S = 1.8
TARGET_LUFS = -14.0
PEAK_DBFS = -1.0
MAX_PUSH_DB = 8.0       # максимум дополнительного сжатия лимитером ради громкости

SCALES = {
    "aeolian": (0, 2, 3, 5, 7, 8, 10),
    "dorian": (0, 2, 3, 5, 7, 9, 10),
    "phrygian": (0, 1, 3, 5, 7, 8, 10),
    "phrygian_dominant": (0, 1, 4, 5, 7, 8, 10),
    "harmonic_minor": (0, 2, 3, 5, 7, 8, 11),
    "locrian": (0, 1, 3, 5, 6, 8, 10),
}
NOTE_NAMES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")


@dataclass(frozen=True)
class TrackSpec:
    path: str      # путь без расширения, относительно корня репозитория
    pool: str      # menu / early / mid / late
    bpm: float
    key: int       # 0 = C ... 11 = B
    mode: str
    seed: int


TRACKS = (
    TrackSpec("Assets/Sound/Music/MenuMusic", "menu", 138, 2, "aeolian", 1101),
    TrackSpec("Assets/Sound/Music/NewMusic/The Last Train to Nowhere3", "early", 140, 4, "phrygian", 2203),
    TrackSpec("Assets/Sound/Music/StartGame_1", "early", 141, 9, "harmonic_minor", 2311),
    TrackSpec("Assets/Sound/Music/start_music3", "early", 142, 7, "dorian", 2417),
    TrackSpec("Assets/Sound/Music/MidGame_1", "mid", 143, 6, "phrygian", 3109),
    TrackSpec("Assets/Sound/Music/MidGame_2", "mid", 144, 0, "phrygian_dominant", 3221),
    TrackSpec("Assets/Sound/Music/MIdGame_3", "mid", 144, 11, "harmonic_minor", 3307),
    TrackSpec("Assets/Sound/Music/MIdGame_4", "mid", 145, 5, "phrygian", 3433),
    TrackSpec("Assets/Sound/Music/EndGame_1", "late", 146, 3, "phrygian", 4111),
    TrackSpec("Assets/Sound/Music/EndGame_2", "late", 147, 8, "locrian", 4229),
    TrackSpec("Assets/Sound/Music/EndGame_3", "late", 147, 1, "phrygian_dominant", 4337),
    TrackSpec("Assets/Sound/Music/EndGame_4", "late", 148, 10, "phrygian", 4441),
)

# Характер пулов. Уровни — относительные, итоговая громкость выставляется мастером по LUFS.
STYLES = {
    "menu": dict(
        intro=16, build=8, drops=(24, 24), brk=24, outro=8,
        kick=0.75, kick_decay=0.10, kick_drive=1.4, bass=0.45, bass_steps=(2, 3),
        bass_cut=(70.0, 900.0), bass_q=1.0, bass_drive=1.3,
        hat=0.5, ohat=0.55, clap=0.0, ride=0.0, perc=0.45, zap=0.0,
        lead=0.18, lead_q=(2.0, 3.0), lead_cut=(300.0, 4500.0), lead_drive=1.2, lead_env=0.25,
        melodic_lead=True, arp=1.0, pad=1.0, drone=0.9,
        reverb_t60=4.2, reverb=0.42, delay=0.45, dark=0.0),
    "early": dict(
        intro=8, build=16, drops=((24, 32), 32), brk=16, outro=8,
        kick=1.0, kick_decay=0.085, kick_drive=2.0, bass=0.46, bass_steps=(1, 2, 3),
        bass_cut=(80.0, 1300.0), bass_q=1.4, bass_drive=1.8,
        hat=0.7, ohat=0.8, clap=0.7, ride=0.0, perc=0.8, zap=0.45,
        lead=0.24, lead_q=(5.0, 7.5), lead_cut=(180.0, 6000.0), lead_drive=2.0, lead_env=0.35,
        melodic_lead=False, arp=0.8, pad=0.7, drone=0.6,
        reverb_t60=3.0, reverb=0.28, delay=0.40, dark=0.3),
    "mid": dict(
        intro=8, build=16, drops=((24, 32), 32), brk=16, outro=8,
        kick=0.92, kick_decay=0.082, kick_drive=2.4, bass=0.48, bass_steps=(1, 2, 3),
        bass_cut=(80.0, 1600.0), bass_q=1.7, bass_drive=2.2,
        hat=0.8, ohat=0.9, clap=1.0, ride=0.6, perc=1.0, zap=0.7,
        lead=0.27, lead_q=(7.0, 10.0), lead_cut=(160.0, 7000.0), lead_drive=2.8, lead_env=0.40,
        melodic_lead=False, arp=0.75, pad=0.55, drone=0.5,
        reverb_t60=2.6, reverb=0.24, delay=0.38, dark=0.6),
    "late": dict(
        intro=8, build=16, drops=((24, 32), 32), brk=16, outro=8,
        kick=0.85, kick_decay=0.078, kick_drive=3.0, bass=0.48, bass_steps=(1, 2, 3),
        bass_cut=(60.0, 1400.0), bass_q=2.2, bass_drive=3.0,
        hat=0.85, ohat=1.0, clap=1.0, ride=0.9, perc=1.0, zap=1.0,
        lead=0.27, lead_q=(9.0, 13.0), lead_cut=(120.0, 5500.0), lead_drive=4.0, lead_env=0.45,
        melodic_lead=False, arp=0.7, pad=0.45, drone=0.8,
        reverb_t60=3.2, reverb=0.22, delay=0.40, dark=1.0),
}

DEFAULT_BAR = dict(
    sec="", kick=0.0, bass=0.0, bass_cut=0.5, hat=0, ohat=0.0, clap=0.0, ride=0.0, perc=0.0,
    lead=0.0, riff=0, lead_cut=0.5, melodic=0.0, arp=0.0, arp_bright=0.5, pad=0.0, pad_cut=0.5,
    drone=0.0, crash=0.0, impact=0.0, riser=0, roll=0, gap=0, zap=0.0, down=0, fill=False, end=False)


# ----------------------------------------------------------------------------- DSP-примитивы

def db(x):
    return 10.0 ** (x / 20.0)


def midi_hz(m):
    return 440.0 * 2.0 ** ((np.asarray(m, dtype=np.float64) - 69.0) / 12.0)


def lerp(a, b, i, n):
    return a + (b - a) * (i / max(1, n - 1))


def osc_phase(freq, phase0=0.0):
    dt = np.asarray(freq, dtype=np.float64) / SR
    ph = np.cumsum(dt)
    ph += phase0
    np.mod(ph, 1.0, out=ph)
    return ph, dt


def blep_saw(phase, dt):
    """Пила с polyBLEP-сглаживанием разрывов (меньше алиасинга, чем у наивной)."""
    y = 2.0 * phase - 1.0
    dt = np.broadcast_to(dt, phase.shape)
    m = phase < dt
    t = phase[m] / dt[m]
    y[m] -= t + t - t * t - 1.0
    m = phase > 1.0 - dt
    t = (phase[m] - 1.0) / dt[m]
    y[m] -= t * t + t + t + 1.0
    return y


def blep_square(phase, dt):
    return 0.5 * (blep_saw(phase, dt) - blep_saw(np.mod(phase + 0.5, 1.0), dt))


_CHUNK = 1 << 15


def svf(x, cutoff, q, want="lp"):
    """TPT state-variable filter (Zavalishin) с поsample-модуляцией cutoff/Q.

    Рекурсию нельзя векторизовать, поэтому внутренний цикл — чистый Python по кускам
    (~0.35 мкс/сэмпл); коэффициенты считаются numpy-ем по кускам, чтобы не держать
    в памяти пять массивов длиной во весь трек.
    """
    x = np.asarray(x, dtype=np.float64)
    n = x.size
    cut = np.asarray(cutoff, dtype=np.float64)
    qq = np.asarray(q, dtype=np.float64)
    lp = np.empty(n)
    bp = np.empty(n)
    ic1 = ic2 = 0.0
    for s in range(0, n, _CHUNK):
        e = min(n, s + _CHUNK)
        fc = np.clip(cut[s:e] if cut.ndim else np.full(e - s, float(cut)), 20.0, SR * 0.45)
        k = 1.0 / (qq[s:e] if qq.ndim else np.full(e - s, float(qq)))
        g = np.tan(np.pi * fc / SR)
        a1 = 1.0 / (1.0 + g * (g + k))
        a2 = g * a1
        a3 = g * a2
        lo = []
        bo = []
        la = lo.append
        ba = bo.append
        for xi, b1, b2, b3 in zip(x[s:e].tolist(), a1.tolist(), a2.tolist(), a3.tolist()):
            v3 = xi - ic2
            v1 = b1 * ic1 + b2 * v3
            v2 = ic2 + b2 * ic1 + b3 * v3
            ic1 = 2.0 * v1 - ic1
            ic2 = 2.0 * v2 - ic2
            la(v2)
            ba(v1)
        lp[s:e] = lo
        bp[s:e] = bo
    if want == "lp":
        return lp
    k_full = 1.0 / qq
    if want == "bp":
        return bp * k_full          # единичное усиление на центральной частоте
    return x - k_full * bp - lp      # hp


def fft_convolve(x, h, block=1 << 16):
    """Свёртка overlap-add кусками (экономит память на длинных сигналах)."""
    x = np.asarray(x, dtype=np.float64)
    n, m = x.size, h.size
    nfft = 1 << int(math.ceil(math.log2(block + m - 1)))
    hf = np.fft.rfft(h, nfft)
    y = np.zeros(n + m - 1)
    for s in range(0, n, block):
        seg = x[s:s + block]
        if not seg.any():
            continue
        r = np.fft.irfft(np.fft.rfft(seg, nfft) * hf, nfft)[:seg.size + m - 1]
        y[s:s + r.size] += r
    return y


def fir_lowpass(fc, taps):
    m = np.arange(taps) - (taps - 1) / 2.0
    h = np.sinc(2.0 * fc / SR * m) * np.blackman(taps)
    return h / h.sum()


def fir_highpass(fc, taps):
    h = -fir_lowpass(fc, taps)
    h[(taps - 1) // 2] += 1.0
    return h


def static_filter(x, h):
    d = (h.size - 1) // 2
    return fft_convolve(x, h)[d:d + np.asarray(x).size]


def band_noise(n, rng, lo, hi):
    """Белый шум, вырезанный в полосу [lo, hi] в частотной области, пик = 1."""
    spec = np.fft.rfft(rng.standard_normal(n))
    f = np.fft.rfftfreq(n, 1.0 / SR)
    mask = np.clip((f - 0.7 * lo) / (0.3 * lo + 1e-9), 0, 1) * np.clip((1.3 * hi - f) / (0.3 * hi), 0, 1)
    y = np.fft.irfft(spec * mask, n)
    return y / (np.abs(y).max() + 1e-12)


def place(buf, x, start, gain=1.0):
    if gain == 0.0 or start >= buf.shape[-1]:
        return
    if start < 0:
        x = x[..., -start:]
        start = 0
    e = min(buf.shape[-1], start + x.shape[-1])
    buf[..., start:e] += gain * x[..., :e - start]


def pan2(x, p):
    th = (p + 1.0) * math.pi / 4.0
    return np.stack((x * math.cos(th), x * math.sin(th))) * math.sqrt(2.0)


def ramp_env(n, attack, release):
    env = np.ones(n)
    a = min(n, max(1, int(attack * SR)))
    r = min(n, max(1, int(release * SR)))
    env[:a] *= np.linspace(0.0, 1.0, a)
    env[n - r:] *= np.linspace(1.0, 0.0, r)
    return env


def limiter(x, thr, lookahead_s=0.004, release_s=0.08, block=32):
    """Векторизованный пиковый лимитер с заглядыванием вперёд (без перегруза на пиках)."""
    n = x.shape[1]
    a = np.abs(x).max(axis=0)
    nb = -(-n // block)
    padded = np.zeros(nb * block)
    padded[:n] = a
    bp = padded.reshape(nb, block).max(axis=1)
    held = bp.copy()
    for k in range(1, max(1, int(lookahead_s * SR / block)) + 1):
        held[:-k] = np.maximum(held[:-k], bp[k:])
    held[1:] = np.maximum(held[1:], bp[:-1])
    g = np.minimum(1.0, thr / np.maximum(held, 1e-9))
    rel = math.exp(-block / (release_s * SR))
    out = []
    cur = 1.0
    for v in g.tolist():
        cur = v if v < cur else v + (cur - v) * rel
        out.append(cur)
    centers = (np.arange(nb) + 0.5) * block
    return x * np.interp(np.arange(n), centers, np.array(out))


def soft_clip(x, knee=0.9):
    ax = np.abs(x)
    over = ax > knee
    y = x.copy()
    y[over] = np.sign(x[over]) * (knee + (1.0 - knee) * np.tanh((ax[over] - knee) / (1.0 - knee)))
    return y


def measure_lufs(x):
    data = np.ascontiguousarray(x.T, dtype=np.float32).tobytes()
    p = subprocess.run(
        ["ffmpeg", "-hide_banner", "-nostats", "-f", "f32le", "-ar", str(SR), "-ac", "2", "-i", "-",
         "-af", "ebur128=framelog=quiet", "-f", "null", "-"],
        input=data, capture_output=True)
    found = re.findall(r"I:\s+(-?[\d.]+) LUFS", p.stderr.decode(errors="replace"))
    if not found:
        raise RuntimeError("ffmpeg ebur128 не вернул громкость:\n" + p.stderr.decode(errors="replace")[-2000:])
    return float(found[-1])


# ----------------------------------------------------------------------------- аранжировка

def build_arrangement(st, rng, pool):
    """Покадровый (по тактам) план трека: intro → build → drop → breakdown → drop → outro."""
    bars = []
    menu = pool == "menu"
    mel = 1.0 if st["melodic_lead"] else 0.0

    def add(sec, **kw):
        d = dict(DEFAULT_BAR)
        d.update(kw)
        d["sec"] = sec
        bars.append(d)

    def roll_for(i, n):
        return (4, 8, 16, 32)[i - (n - 4)] if i >= n - 4 else 0

    n = st["intro"]
    for i in range(n):
        if menu:
            add("intro", pad=1.0, pad_cut=lerp(0.15, 0.5, i, n), drone=1.0,
                arp=0.7 if i >= 4 else 0.0, arp_bright=lerp(0.15, 0.5, i, n),
                kick=1.0 if i >= 8 else 0.0, hat=1 if i >= 8 else 0, ohat=st["ohat"] if i >= 12 else 0.0,
                bass=0.8 if i >= 12 else 0.0, bass_cut=0.2, fill=(i == n - 1), riser=4 if i == n - 4 else 0)
        else:
            add("intro", kick=1.0, hat=1, ohat=st["ohat"] if i >= 4 else 0.0, pad=0.6,
                pad_cut=lerp(0.2, 0.45, i, n), drone=1.0, bass=0.8 if i >= 4 else 0.0,
                bass_cut=lerp(0.1, 0.3, i, n), perc=1.0 if i >= 4 else 0.0,
                fill=(i == n - 1), riser=4 if i == n - 4 else 0)

    n = st["build"]
    h = n // 2
    for i in range(n):
        add("build", kick=1.0, bass=1.0, bass_cut=lerp(0.3, 0.65, i, n), hat=2, ohat=st["ohat"], perc=1.0,
            clap=st["clap"] if i >= h else 0.0, arp=st["arp"] * 0.8, arp_bright=lerp(0.2, 0.8, i, n),
            lead=0.8 if i >= h else 0.0, lead_cut=lerp(0.05, 0.45, i - h, n - h) if i >= h else 0.0, melodic=mel,
            pad=0.35, pad_cut=0.4, drone=0.5, riser=8 if i == n - 8 else 0, roll=roll_for(i, n),
            gap=2 if i == n - 1 else 0, fill=(i % 8 == 7 and i != n - 1))

    def drop(name, n, second):
        half = n // 2
        for i in range(n):
            phrase = i % 8
            mini = i == half - 1
            add(name, kick=1.0, bass=1.0, bass_cut=0.75 + (0.1 if second else 0.0), hat=2, ohat=st["ohat"],
                perc=1.0, clap=st["clap"], ride=st["ride"] if (i >= half or second) else 0.0,
                lead=0.0 if (second and i < 4) else 1.0, riff=(2 if second else 0) + (1 if i >= half else 0),
                lead_cut=lerp(0.3, 0.85, phrase, 8), melodic=mel,
                arp=st["arp"] if ((i // 8) % 2 == 1 or second) else 0.0, arp_bright=0.7,
                pad=0.45 if second else 0.3, pad_cut=0.55, drone=0.3,
                crash=1.0 if i % 16 == 0 else 0.0, impact=1.0 if i == 0 else 0.0, down=2 if i == 0 else 0,
                zap=st["zap"], fill=(phrase == 7 and not mini), gap=1 if mini else 0,
                roll=16 if mini else 0, riser=2 if i == half - 2 else 0)

    d1, d2 = st["drops"]
    if isinstance(d1, tuple):
        d1 = int(rng.choice(d1))
    drop("drop1", d1, False)

    n = st["brk"]
    lead_from = n // 4
    for i in range(n):
        add("break", pad=1.0, pad_cut=lerp(0.25, 0.85, i, n), drone=1.0, arp=st["arp"],
            arp_bright=lerp(0.3, 1.0, i, n), lead=0.8 if i >= lead_from else 0.0, melodic=1.0,
            riff=1 if i >= n // 2 else 0, lead_cut=lerp(0.35, 0.75, i, n),
            hat=1 if i >= n - 8 else 0, bass=0.6 if i >= n - 4 else 0.0, bass_cut=0.2,
            riser=8 if i == n - 8 else 0, roll=roll_for(i, n), gap=2 if i == n - 1 else 0,
            down=4 if i == 0 else 0, crash=1.0 if i == 0 else 0.0)

    drop("drop2", d2, True)

    n = st["outro"]
    h = n // 2
    for i in range(n):
        last = i == n - 1
        add("outro", kick=1.0, bass=0.0 if last else 1.0, bass_cut=lerp(0.6, 0.15, i, n),
            hat=0 if last else (2 if i < h else 1), ohat=st["ohat"] if i < h else 0.0,
            perc=1.0 if i < h else 0.0, clap=st["clap"] if i < h else 0.0,
            arp=st["arp"] * 0.5 if i < h else 0.0, arp_bright=lerp(0.6, 0.2, i, n),
            pad=lerp(0.3, 0.8, i, n), pad_cut=lerp(0.5, 0.2, i, n), drone=0.6,
            crash=1.0 if i == 0 else 0.0, down=2 if i == n - 2 else 0, end=last)
    return bars


# ----------------------------------------------------------------------------- трек

class Song:
    def __init__(self, spec: TrackSpec):
        self.spec = spec
        self.st = STYLES[spec.pool]
        self.rng = np.random.default_rng(spec.seed)
        self.scale = SCALES[spec.mode]
        self.step_s = 60.0 / spec.bpm / 4.0
        self.bars = build_arrangement(self.st, self.rng, spec.pool)
        self.nbars = len(self.bars)
        self.N = int(round((self.nbars * 16 * self.step_s + TAIL_S) * SR))
        self.bass_midi = 28 + (spec.key - 4) % 12          # E1..D#2
        self.lead_midi = self.bass_midi + 24
        bass_hz = float(midi_hz(self.bass_midi))
        self.kick_hz = bass_hz if bass_hz <= 58.0 else bass_hz * 2.0 / 3.0
        self.kicks = []
        r = self.rng
        st = self.st
        self.lead_wave = "saw" if r.random() < 0.6 else "square"
        self.lead_q = float(r.uniform(*st["lead_q"]))
        self.lead_decay = float(r.uniform(0.06, 0.14))
        self.lfo_bars = int(r.choice([4, 8, 16]))
        self.delay_steps = int(r.choice([3, 3, 6]))
        self.arp_ratio = float(r.choice([1.0, 2.0, 3.0, 1.5] if st["dark"] < 0.7 else [3.5, 1.41, 2.76, 4.0]))
        self.arp_decay = float(r.uniform(0.08, 0.18))
        self.fill_type = int(r.integers(0, 3))
        self.progression = [[0, 5, 6, 0], [0, 1, 0, 6], [0, 3, 5, 4], [0, 5, 3, 6], [0, 6, 5, 6],
                            [0, 1, 5, 0]][int(r.integers(0, 6))]
        self.chord_bars = 4 if spec.pool == "menu" else int(r.choice([2, 4]))
        self.riffs = self.make_riffs()
        self.arp_pattern = self.make_arp_pattern()
        self.bass_pattern = self.make_bass_pattern()
        self.perc_pattern = self.make_perc_pattern()
        self.hat_vel = [0.3, 0.2, 0.55, 0.24] if r.random() < 0.5 else [0.22, 0.32, 0.55, 0.3]

    # --- музыкальные помощники
    def semi(self, deg):
        o, i = divmod(int(deg), 7)
        return 12 * o + self.scale[i]

    def s2n(self, step):
        return int(round(step * self.step_s * SR))

    def muted(self, bar, step_in_bar):
        if bar["end"]:
            return step_in_bar > 0
        return bar["gap"] > 0 and step_in_bar >= 16 - 4 * bar["gap"]

    def chord(self, b):
        return self.progression[(b // self.chord_bars) % 4]

    def curve(self, key, n0=0, n1=None):
        n1 = self.N if n1 is None else n1
        xp = np.array([self.s2n(16 * b) for b in range(self.nbars)] + [self.N], dtype=np.float64)
        fp = np.array([float(bar[key]) for bar in self.bars] + [float(self.bars[-1][key])])
        return np.interp(np.arange(n0, n1, dtype=np.float64), xp, fp)

    def regions(self, key):
        out, start = [], None
        for b, bar in enumerate(self.bars):
            on = bar[key] > 0
            if on and start is None:
                start = b
            if not on and start is not None:
                out.append((start, b))
                start = None
        if start is not None:
            out.append((start, self.nbars))
        return out

    # --- генерация материала
    def make_riffs(self):
        r = self.rng
        dark = self.st["dark"]
        weights = {0: 6.0, 7: 3.0, 1: 2.0 + 2.0 * dark, 4: 2.2, 2: 1.6, 3: 1.0, 5: 1.0, 6: 0.8 + dark,
                   -1: 1.0, -3: 0.8, 8: 0.8 + dark, 9: 0.6, 11: 0.5}
        degs = list(weights)
        w = np.array([weights[d] for d in degs])
        w /= w.sum()
        density = 0.62 if self.spec.pool == "menu" else float(r.uniform(0.7, 0.88))

        def rand_step():
            if r.random() > density:
                return (None, 0, False)
            return (int(r.choice(degs, p=w)), int(r.random() < 0.3), bool(r.random() < 0.18))

        def steps(k):
            return [rand_step() for _ in range(k)]

        def mutate(seq, p):
            return [rand_step() if r.random() < p else s for s in seq]

        def shift(seq, d, p=1.0):
            return [(s[0] + d, s[1], s[2]) if (s[0] is not None and r.random() < p) else s for s in seq]

        motif = steps(8)
        motif[0] = (0, 1, False)
        bar1 = motif + mutate(motif, 0.35)
        bar2 = motif + steps(8)
        riff_a = bar1 + bar2
        riff_b = bar1 + shift(mutate(bar2, 0.5), int(r.choice([2, 4, -1])), 0.6)
        riff_c = shift(mutate(riff_a, 0.25), 7, 0.3)
        riff_d = mutate(shift(riff_b, int(r.choice([1, 3, 4])), 0.4), 0.2)
        return [riff_a, riff_b, riff_c, riff_d]

    def make_arp_pattern(self):
        r = self.rng
        cell = list(r.permutation(4))
        pat = []
        for i in range(16):
            if r.random() < 0.12 and i % 4 != 0:
                pat.append(None)
                continue
            tone = int(cell[i % 4])
            octv = 1 if (i // 4) % 2 == 1 and r.random() < 0.7 else 0
            pat.append((tone, octv))
        return pat

    def make_bass_pattern(self):
        r = self.rng
        pat = np.zeros(64, dtype=int)
        var = int(r.integers(0, 4))
        if var == 0:
            pat[60:64] = 12
        elif var == 1:
            pat[48:64] = self.semi(1)
        elif var == 2:
            pat[56:64] = self.semi(-1)
        else:
            pat[[61, 62, 63]] = [12, 7, 12]
        return pat

    def make_perc_pattern(self):
        r = self.rng
        cand = [s for s in range(16) if s % 4 != 0]
        hits = r.choice(cand, size=int(r.integers(3, 6)), replace=False)
        return {int(s): (float(r.uniform(450, 1100)), float(r.uniform(-0.6, 0.6))) for s in hits}

    # --- синтез одиночных звуков
    def make_kick(self):
        st = self.st
        n = int(SR * (st["kick_decay"] * 1.3 + 0.05))
        t = np.arange(n) / SR
        f = self.kick_hz + 260.0 * np.exp(-t / 0.011) + 1800.0 * np.exp(-t / 0.0018)
        body = np.sin(2.0 * np.pi * np.cumsum(f) / SR)
        env = np.exp(-t / st["kick_decay"]) * np.clip((n - np.arange(n)) / (0.025 * SR), 0.0, 1.0)
        click = np.diff(self.rng.standard_normal(n + 1)) * np.exp(-t / 0.0012) * 0.15
        x = body * env + click
        d = st["kick_drive"]
        return np.tanh(d * x) / math.tanh(d)

    def make_closed_hat(self):
        n = int(0.06 * SR)
        t = np.arange(n) / SR
        return band_noise(n, self.rng, 7000, 16000) * np.exp(-t / 0.016) * ramp_env(n, 0.0005, 0.005)

    def make_open_hat(self):
        n = int(min(0.24, self.step_s * 1.8) * SR)
        t = np.arange(n) / SR
        metal = sum(np.sign(np.sin(2 * np.pi * f * t)) for f in (3140.0, 4410.0, 5230.0, 6470.0))
        metal = static_filter(metal, fir_highpass(6000, 127))
        x = band_noise(n, self.rng, 6500, 15000) + 0.08 * metal
        return x * np.exp(-t / 0.07) * ramp_env(n, 0.001, 0.02)

    def make_clap(self):
        n = int(0.22 * SR)
        t = np.arange(n) / SR
        nz = band_noise(n, self.rng, 900, 4000)
        env = np.zeros(n)
        for k, off in enumerate((0.0, 0.009, 0.018)):
            tt = t - off
            env += np.where(tt >= 0, np.exp(-np.clip(tt, 0, None) / 0.006), 0) * (0.8 if k < 2 else 1.0)
        env += np.where(t >= 0.018, np.exp(-np.clip(t - 0.018, 0, None) / 0.06), 0) * 0.6
        return nz * env * ramp_env(n, 0.0003, 0.02)

    def make_snare(self):
        n = int(0.16 * SR)
        t = np.arange(n) / SR
        body = np.sin(2 * np.pi * np.cumsum(190 + 80 * np.exp(-t / 0.01)) / SR) * np.exp(-t / 0.04)
        nz = band_noise(n, self.rng, 1200, 9000) * np.exp(-t / 0.06)
        return (0.6 * body + 0.7 * nz) * ramp_env(n, 0.0003, 0.01)

    def make_ride(self):
        n = int(0.45 * SR)
        t = np.arange(n) / SR
        metal = sum(np.sign(np.sin(2 * np.pi * f * t + p)) for f, p in
                    ((2960.0, 0.1), (3700.0, 1.3), (4980.0, 2.1), (6210.0, 0.7), (7330.0, 2.9)))
        x = static_filter(metal, fir_highpass(5000, 127)) * 0.2 + 0.4 * band_noise(n, self.rng, 7000, 15000)
        return x * np.exp(-t / 0.18) * ramp_env(n, 0.0005, 0.03)

    def make_crash(self):
        n = int(2.4 * SR)
        t = np.arange(n) / SR
        env = np.exp(-t / 0.65) * ramp_env(n, 0.001, 0.2)
        return np.stack((band_noise(n, self.rng, 3500, 14000), band_noise(n, self.rng, 3500, 14000))) * env

    def make_perc(self, f0):
        n = int(0.09 * SR)
        t = np.arange(n) / SR
        ph = 2 * np.pi * np.cumsum(f0 * (1 + 0.8 * np.exp(-t / 0.006))) / SR
        return (np.sin(ph) * np.exp(-t / 0.025) + 0.15 * band_noise(n, self.rng, 2000, 8000) * np.exp(-t / 0.008)) \
            * ramp_env(n, 0.0005, 0.01)

    def make_impact(self):
        n = int(2.2 * SR)
        t = np.arange(n) / SR
        sub = np.sin(2 * np.pi * np.cumsum(35 + 55 * np.exp(-t / 0.12)) / SR) * np.exp(-t / 0.55)
        thump = band_noise(n, self.rng, 40, 400) * np.exp(-t / 0.08)
        return (sub + 0.4 * thump) * ramp_env(n, 0.002, 0.3)

    def make_riser(self, bars):
        n = self.s2n(16 * bars)
        t = np.arange(n) / n
        cut = 400.0 * (10000.0 / 400.0) ** t
        out = []
        for _ in range(2):
            out.append(svf(self.rng.standard_normal(n), cut, 2.2, "bp"))
        x = np.stack(out) * (t ** 2)
        if self.st["dark"] > 0.5:
            ph, dt = osc_phase(100.0 * 16.0 ** t)
            tone = svf(blep_saw(ph, dt), 3000.0, 0.8) * (t ** 3) * 0.25
            x += tone
        return x * ramp_env(n, 0.01, 0.005)

    def make_down(self, bars):
        n = self.s2n(16 * bars)
        t = np.arange(n) / n
        cut = 9000.0 * (150.0 / 9000.0) ** t
        env = np.exp(-3.5 * t)
        out = [svf(self.rng.standard_normal(n), cut, 1.2) for _ in range(2)]
        sweep = np.sin(2 * np.pi * np.cumsum(1500.0 * (60.0 / 1500.0) ** t) / SR) * 0.35
        return (np.stack(out) * 0.6 + sweep) * env * ramp_env(n, 0.002, 0.05)

    def make_zap(self, kind):
        n = int(0.22 * SR)
        t = np.arange(n) / SR
        if kind == 0:
            f = 150 + 3000 * np.exp(-t / 0.03)
        elif kind == 1:
            f = 200 * 12.0 ** (t / t[-1])
        else:
            f = 700 + 300 * np.sin(2 * np.pi * 30 * t)
        ph = 2 * np.pi * np.cumsum(f) / SR
        y = np.sin(ph + 2.0 * np.exp(-t / 0.05) * np.sin(1.41 * ph))
        return y * np.exp(-t / 0.08) * ramp_env(n, 0.001, 0.02)

    def bass_note(self, midi, cut, accent):
        st = self.st
        n = int(self.step_s * SR * 0.92)
        t = np.arange(n) / SR
        f = float(midi_hz(midi))
        ph, dt = osc_phase(np.full(n, f))
        x = 0.8 * blep_saw(ph, dt) + 0.6 * np.sin(2 * np.pi * f * t)
        lo, hi = st["bass_cut"]
        c = lo * (hi / lo) ** cut
        fc = c * (1.0 + 3.0 * np.exp(-t / 0.012) * (1.0 + 0.5 * accent))
        y = svf(x, fc, st["bass_q"])
        d = st["bass_drive"]
        y = np.tanh(d * y) / math.tanh(d)
        amp = (0.75 + 0.25 * np.exp(-t / 0.03)) * ramp_env(n, 0.0015, 0.005)
        return y * amp

    def fm_pluck(self, midi, bright):
        n = int(0.34 * SR)
        t = np.arange(n) / SR
        f = float(midi_hz(midi))
        idx = (0.4 + 4.0 * bright) * np.exp(-t / 0.05)
        y = np.sin(2 * np.pi * f * t + idx * np.sin(2 * np.pi * self.arp_ratio * f * t))
        return y * np.exp(-t / self.arp_decay) * ramp_env(n, 0.001, 0.02)

    # --- слои
    def render_drums(self):
        st, N = self.st, self.N
        kick = np.zeros(N, dtype=np.float32)
        drums = np.zeros((2, N), dtype=np.float32)
        send = np.zeros(N, dtype=np.float32)     # в ревер
        k_s, ch, oh, cl, sn, rd = (self.make_kick(), self.make_closed_hat(), self.make_open_hat(),
                                   self.make_clap(), self.make_snare(), self.make_ride())
        crash, impact = self.make_crash(), self.make_impact()
        percs = {s: pan2(self.make_perc(f), p) for s, (f, p) in self.perc_pattern.items()}
        ch2 = pan2(ch, 0.15)
        oh2 = pan2(oh, -0.1)
        rd2 = pan2(rd, 0.3)
        cl2 = pan2(cl, 0.0)
        roll_start = None
        for b, bar in enumerate(self.bars):
            base = 16 * b
            for s in range(16):
                if self.muted(bar, s):
                    continue
                n0 = self.s2n(base + s)
                beat, sub = divmod(s, 4)
                if bar["kick"] > 0 and sub == 0:
                    skip = bar["fill"] and beat == 3 and self.fill_type == 0
                    if not skip:
                        place(kick, k_s, n0, st["kick"] * bar["kick"])
                        self.kicks.append(n0)
                if bar["kick"] > 0 and bar["fill"] and self.fill_type in (1, 2) and s in (13, 14, 15):
                    if (self.fill_type == 1 and s == 14) or (self.fill_type == 2 and s in (13, 15)):
                        place(kick, k_s, n0, st["kick"] * 0.8)
                        self.kicks.append(n0)
                if bar["hat"] == 2 or (bar["hat"] == 1 and sub == 2):
                    vel = self.hat_vel[sub] if bar["hat"] == 2 else 0.5
                    place(drums, ch2, n0, 0.19 * st["hat"] * vel)
                if bar["ohat"] > 0 and sub == 2:
                    place(drums, oh2, n0, 0.11 * bar["ohat"])
                if bar["ride"] > 0 and sub in (0, 2):
                    place(drums, rd2, n0, 0.05 * bar["ride"] * (1.0 if sub == 2 else 0.6))
                if bar["clap"] > 0 and s in (4, 12):
                    place(drums, cl2, n0, 0.32 * bar["clap"])
                    place(send, cl, n0, 0.12 * bar["clap"])
                if bar["perc"] > 0 and s in percs:
                    place(drums, percs[s], n0, 0.10 * st["perc"] * bar["perc"])
            if bar["crash"] > 0:
                place(drums, crash, self.s2n(base), 0.09 * bar["crash"])
            if bar["impact"] > 0:
                place(drums, pan2(impact, 0.0), self.s2n(base), 0.30)
                place(send, impact, self.s2n(base), 0.15)
            if bar["roll"]:
                if roll_start is None:
                    roll_start = b
                nroll = b - roll_start + 1
                total = nroll
                while roll_start + total < self.nbars and self.bars[roll_start + total]["roll"]:
                    total += 1
                d = bar["roll"]
                for j in range(d):
                    p = ((b - roll_start) + j / d) / total
                    pitch = 1.0 + 0.3 * p
                    x = np.interp(np.arange(0, sn.size, pitch), np.arange(sn.size), sn)
                    n0 = self.s2n(base + j * 16.0 / d)
                    place(drums, pan2(x, 0.0), n0, 0.22 * (0.25 + 0.75 * p))
                    place(send, x, n0, 0.08 * (0.25 + 0.75 * p))
            else:
                roll_start = None
        return kick, drums, send

    def render_bass(self):
        st = self.st
        bass = np.zeros(self.N, dtype=np.float32)
        cache = {}
        acc_pat = (0.0, 1.0, 0.4, 0.7)
        for b, bar in enumerate(self.bars):
            if bar["bass"] <= 0:
                continue
            for s in range(16):
                beat, sub = divmod(s, 4)
                if sub not in st["bass_steps"] or self.muted(bar, s):
                    continue
                gs = 16 * b + s
                midi = self.bass_midi + int(self.bass_pattern[gs % 64])
                if bar["fill"] and beat == 3:
                    midi = self.bass_midi + (12 if sub == 3 else 0)
                cut = round(float(bar["bass_cut"]) * 16) / 16
                key = (midi, cut, acc_pat[sub])
                if key not in cache:
                    cache[key] = self.bass_note(midi, cut, acc_pat[sub])
                place(bass, cache[key], self.s2n(gs), st["bass"] * bar["bass"])
        return bass

    def lead_events(self, b0, b1):
        ev = []
        for gs in range(16 * b0, 16 * b1):
            bar = self.bars[gs // 16]
            s = gs % 16
            if bar["lead"] <= 0 or self.muted(bar, s):
                continue
            idx = gs % 32
            deg, acc, slide = self.riffs[bar["riff"]][idx]
            melodic = bar["melodic"] > 0
            if melodic and idx % 2:
                continue
            if deg is None:
                continue
            gate = 1.8 if melodic else (1.0 if slide else 0.55)
            ev.append(dict(step=gs, gate=gate, midi=self.lead_midi + self.semi(deg) + (12 if melodic else 0),
                           acc=acc, slide=slide or melodic, level=bar["lead"]))
        return ev

    def render_lead(self):
        """Кислотный лид: пила/меандр → резонансный ФНЧ с огибающей и медленным LFO."""
        st = self.st
        out = np.zeros(self.N, dtype=np.float32)
        lo, hi = st["lead_cut"]
        for b0, b1 in self.regions("lead"):
            ev = self.lead_events(b0, b1)
            if not ev:
                continue
            n0 = self.s2n(16 * b0)
            n1 = min(self.N, self.s2n(16 * b1) + int(0.4 * SR))
            L = n1 - n0
            pitch = np.full(L, float(ev[0]["midi"]))
            amp = np.zeros(L)
            fenv = np.zeros(L)
            starts = [self.s2n(e["step"]) - n0 for e in ev]
            ends = [min(L, self.s2n(e["step"] + e["gate"]) - n0) for e in ev]
            atk = int(0.002 * SR)
            for i, e in enumerate(ev):
                a, z = starts[i], ends[i]
                nxt = starts[i + 1] if i + 1 < len(ev) else L
                pitch[a:nxt] = e["midi"]
                legato = i > 0 and e["slide"] and ends[i - 1] >= a - 1
                if legato:
                    g = min(int(0.06 * SR), nxt - a)
                    pitch[a:a + g] = np.linspace(ev[i - 1]["midi"], e["midi"], g)
                lvl = e["level"] * (1.0 + 0.25 * e["acc"])
                seg = np.full(max(0, z - a), lvl)
                if not legato and seg.size:
                    k = min(atk, seg.size)
                    seg[:k] *= np.linspace(0.0, 1.0, k)
                amp[a:a + seg.size] = np.maximum(amp[a:a + seg.size], seg)
                rel = int((0.12 if e["gate"] > 1.5 else 0.015) * SR)
                rz = min(L, z + rel)
                if rz > z:
                    amp[z:rz] = np.maximum(amp[z:rz], lvl * np.linspace(1.0, 0.0, rz - z))
                if not legato:
                    j = i + 1
                    while j < len(ev) and ev[j]["slide"] and ends[j - 1] >= starts[j] - 1:
                        j += 1
                    stop = starts[j] if j < len(ev) else L
                    tt = np.arange(stop - a) / SR
                    fenv[a:stop] = (1.0 + 0.8 * e["acc"]) * np.exp(-tt / self.lead_decay)
            mel = self.curve("melodic", n0, n1)
            t = (np.arange(n0, n1)) / SR
            bar_s = 16 * self.step_s
            lfo = 0.12 * np.sin(2 * np.pi * t / (self.lfo_bars * bar_s))
            norm = np.clip(self.curve("lead_cut", n0, n1) * 0.75 + st["lead_env"] * fenv * (1 - 0.6 * mel) + lfo,
                           0.0, 1.05)
            fc = lo * (hi / lo) ** norm
            q = self.lead_q * (1 - mel) + 1.6 * mel
            f = midi_hz(pitch)
            ph, dt = osc_phase(f, 0.0)
            osc = blep_saw(ph, dt) if self.lead_wave == "saw" else blep_square(ph, dt)
            ph2, dt2 = osc_phase(f * 1.006, 0.37)
            osc = osc + mel * 0.7 * blep_saw(ph2, dt2)
            y = svf(0.5 * osc, fc, q)
            d = st["lead_drive"]
            y = np.tanh(d * y) / math.tanh(d)
            out[n0:n1] += (y * amp * st["lead"]).astype(np.float32)
        return out

    def render_arp(self):
        st = self.st
        out = np.zeros((2, self.N), dtype=np.float32)
        cache = {}
        pans = (-0.45, 0.45)
        for b, bar in enumerate(self.bars):
            if bar["arp"] <= 0:
                continue
            root = self.chord(b)
            tones = (root, root + 2, root + 4, root + 7)
            for s in range(16):
                if self.muted(bar, s):
                    continue
                cell = self.arp_pattern[s]
                if cell is None:
                    continue
                tone, octv = cell
                midi = self.lead_midi + 12 + self.semi(tones[tone]) + 12 * octv
                br = round(float(bar["arp_bright"]) * 8) / 8
                key = (midi, br)
                if key not in cache:
                    cache[key] = self.fm_pluck(midi, br)
                place(out, pan2(cache[key], pans[s % 2]), self.s2n(16 * b + s), 0.13 * bar["arp"])
        return out

    def render_pad(self):
        st = self.st
        N = self.N
        level = self.curve("pad")
        if level.max() <= 0:
            return np.zeros((2, N), dtype=np.float32)
        bounds = [self.s2n(16 * b) for b in range(self.nbars)] + [N]
        voices = []
        for v in range(4):
            arr = np.empty(N)
            for b in range(self.nbars):
                d = self.chord(b)
                semis = (self.semi(d) - 12, self.semi(d), self.semi(d + 2), self.semi(d + 4))
                arr[bounds[b]:bounds[b + 1]] = self.lead_midi + semis[v]
            voices.append(arr)
        spread = 0.10 + 0.08 * st["dark"]
        out = np.zeros((2, N))
        for v, arr in enumerate(voices):
            for c in range(2):
                for dtn in (-spread, 0.0, spread):
                    ph, dt = osc_phase(midi_hz(arr + dtn + (0.03 if c else -0.03)), float(self.rng.random()))
                    out[c] += blep_saw(ph, dt) * (0.5 if v == 0 else 0.33)
                    del ph, dt
        del voices
        t = np.arange(N) / SR
        lfo = 0.08 * np.sin(2 * np.pi * t / (16 * 16 * self.step_s))
        fc = 150.0 * (6000.0 / 150.0) ** np.clip(self.curve("pad_cut") * 0.8 + lfo, 0, 1)
        del t, lfo
        res = np.zeros((2, N), dtype=np.float32)
        for c in range(2):
            res[c] = svf(out[c], fc, 0.9) * level * 0.08 * st["pad"]
        return res

    def render_drone(self):
        st = self.st
        N = self.N
        level = self.curve("drone") * st["drone"]
        t = np.arange(N) / SR
        f = float(midi_hz(self.bass_midi + 12))
        tone = (np.sin(2 * np.pi * f * t) + 0.4 * np.sin(2 * np.pi * f * 1.5 * t + 0.5)) \
            * (0.6 + 0.4 * np.sin(2 * np.pi * t / 7.3))
        out = np.zeros((2, N), dtype=np.float32)
        for c in range(2):
            cut = 300.0 * 10.0 ** (0.5 + 0.5 * np.sin(2 * np.pi * t / (11.0 + 3.0 * c) + c))
            wind = svf(self.rng.standard_normal(N), cut, 3.0, "bp")
            out[c] = (0.05 * tone + 0.06 * wind) * level
        return out

    def render_fx(self):
        st = self.st
        fx = np.zeros((2, self.N), dtype=np.float32)
        delay_send = np.zeros(self.N, dtype=np.float32)
        for b, bar in enumerate(self.bars):
            n0 = self.s2n(16 * b)
            if bar["riser"]:
                x = self.make_riser(bar["riser"])
                place(fx, x, n0, 0.16)
            if bar["down"]:
                place(fx, self.make_down(bar["down"]), n0, 0.13)
            if bar["zap"] > 0 and self.rng.random() < 0.45 * bar["zap"]:
                s = int(self.rng.choice([3, 5, 7, 9, 11, 13, 15]))
                z = self.make_zap(int(self.rng.integers(0, 3)))
                place(fx, pan2(z, float(self.rng.uniform(-0.7, 0.7))), self.s2n(16 * b + s), 0.08)
                place(delay_send, z, self.s2n(16 * b + s), 0.12)
        return fx, delay_send

    def sidechain(self, depth, release_s):
        g = np.ones(self.N, dtype=np.float32)
        r = int(release_s * SR)
        a = int(0.002 * SR)
        shape = 1.0 - depth * (1.0 - np.linspace(0.0, 1.0, r)) ** 2
        shape[:a] = 1.0 - depth * np.linspace(0.0, 1.0, a)
        shape = shape.astype(np.float32)
        for k in self.kicks:
            seg = g[k:k + r]
            np.minimum(seg, shape[:seg.size], out=seg)
        return g

    def make_ir(self, t60, seed_off):
        n = int(t60 * 0.8 * SR)
        rng = np.random.default_rng(self.spec.seed + seed_off)
        t = np.arange(n) / SR
        x = rng.standard_normal(n) * np.exp(-6.91 * t / t60)
        x = svf(x, 800.0 + 8000.0 * np.exp(-t / (t60 / 3.0)), 0.7)
        pre = int(0.022 * SR)
        x = np.concatenate((np.zeros(pre), x))
        return x / math.sqrt(float(np.sum(x * x)))

    # --- сведение
    def render(self, verbose=True):
        st = self.st
        t0 = time.time()
        kick, drums, rev_send = self.render_drums()
        bass = self.render_bass()
        lead = self.render_lead()
        arp = self.render_arp()
        pad = self.render_pad()
        drone = self.render_drone()
        fx, dly_send = self.render_fx()
        sc_pad = self.sidechain(0.55, 0.6 * 4 * self.step_s)
        sc_bass = self.sidechain(1.0, 0.8 * self.step_s)
        sc_lead = self.sidechain(0.35, 0.5 * 4 * self.step_s)
        if verbose:
            for name, x in (("kick", kick), ("bass", bass), ("drums", drums), ("lead", lead), ("arp", arp),
                            ("pad", pad), ("drone", drone), ("fx", fx)):
                print(f"    {name:6s} rms={20 * math.log10(float(np.sqrt(np.mean(np.square(x, dtype=np.float64)))) + 1e-12):6.1f} dB"
                      f"  peak={float(np.abs(x).max()):.2f}", flush=True)

        bass *= sc_bass
        lead *= sc_lead
        pad *= sc_pad
        # посылы
        rev_send += st["reverb"] * (pad[0] + pad[1]) * 0.5 + 0.35 * (arp[0] + arp[1]) + 0.15 * lead \
            + 0.25 * (fx[0] + fx[1])
        dly_send += st["delay"] * lead + 0.4 * (arp[0] + arp[1]) * 0.5
        rev_in = static_filter(rev_send, fir_highpass(250.0, 511))
        rev = np.zeros((2, self.N), dtype=np.float32)
        for c in range(2):
            rev[c] = fft_convolve(rev_in, self.make_ir(st["reverb_t60"], 17 + c))[:self.N]
        del rev_in, rev_send
        dsrc = static_filter(static_filter(dly_send, fir_highpass(300.0, 511)), fir_lowpass(4000.0, 255))
        d = self.s2n(self.delay_steps)
        dly = np.zeros((2, self.N), dtype=np.float32)
        fb = 0.45
        for k in range(1, 7):
            off = d * k
            if off >= self.N:
                break
            dly[(k + 1) % 2, off:] += (fb ** k) * dsrc[:self.N - off]
        del dsrc, dly_send
        ret = (rev * 0.9 + dly * 0.6) * sc_pad

        mix = np.zeros((2, self.N))
        mono = kick.astype(np.float64) + bass
        for c in range(2):
            mix[c] = mono + drums[c] + pad[c] + arp[c] + lead + drone[c] + fx[c] + ret[c]
        del kick, bass, drums, pad, arp, lead, drone, fx, ret, rev, dly, mono
        # моно-совместимый низ: срезаем стерео-разницу ниже ~140 Гц
        mid = 0.5 * (mix[0] + mix[1])
        side = static_filter(0.5 * (mix[0] - mix[1]), fir_highpass(140.0, 1023))
        mix[0] = mid + side
        mix[1] = mid - side
        del mid, side
        # мягкий срез верха, чтобы хэты не резали
        h = fir_lowpass(15000.0, 255)
        for c in range(2):
            mix[c] = static_filter(mix[c], h)
        # фейды
        fi = int(FADE_IN_S * SR)
        fo = int(FADE_OUT_S * SR)
        mix[:, :fi] *= np.linspace(0.0, 1.0, fi)
        mix[:, -fo:] *= 0.5 * (1 + np.cos(np.linspace(0.0, np.pi, fo)))
        if verbose:
            print(f"    mixed in {time.time() - t0:.0f}s", flush=True)
        return self.master(mix, verbose)

    def master(self, mix, verbose):
        """Лимитер + мягкий клип, затем громкость к TARGET_LUFS с потолком PEAK_DBFS по пику.

        Если до цели не хватает запаса по пику, сигнал сильнее давится лимитером
        (не больше MAX_PUSH_DB), иначе трек просто остаётся чуть тише цели.
        """
        base = -20.0 * math.log10(float(np.abs(mix).max()) + 1e-12)
        push = 0.0
        while True:
            y = soft_clip(limiter(mix * db(base + push), 0.9), 0.9)
            lufs = measure_lufs(y)
            peak_db = 20.0 * math.log10(float(np.abs(y).max()))
            scale = TARGET_LUFS - lufs
            over = peak_db + scale - PEAK_DBFS
            if verbose:
                print(f"    limiter push {push:+.1f} dB -> {lufs:.1f} LUFS, peak {peak_db:.1f} dBFS", flush=True)
            if over <= 0.05 or push >= MAX_PUSH_DB:
                scale = min(scale, PEAK_DBFS - peak_db)
                break
            push = min(MAX_PUSH_DB, push + 1.3 * over)
        y *= db(scale)
        return y.astype(np.float32), lufs + scale


# ----------------------------------------------------------------------------- запуск

def describe(spec):
    return f"{os.path.basename(spec.path)}: {spec.pool}, {spec.bpm:g} BPM, {NOTE_NAMES[spec.key]} {spec.mode}, seed {spec.seed}"


def render_track(spec, out_dir=None, wav_dir=None):
    t0 = time.time()
    print("[start] " + describe(spec), flush=True)
    song = Song(spec)
    audio, lufs = song.render(verbose=True)
    base = os.path.basename(spec.path)
    out = os.path.join(out_dir, base + ".ogg") if out_dir else os.path.join(REPO, spec.path + ".ogg")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    data = np.ascontiguousarray(audio.T).tobytes()
    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-f", "f32le", "-ar", str(SR), "-ac", "2",
           "-i", "-", "-c:a", "libvorbis", "-q:a", "5", out]
    subprocess.run(cmd, input=data, check=True)
    if wav_dir:
        os.makedirs(wav_dir, exist_ok=True)
        subprocess.run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-f", "f32le", "-ar", str(SR),
                        "-ac", "2", "-i", "-", "-c:a", "pcm_s16le", os.path.join(wav_dir, base + ".wav")],
                       input=data, check=True)
    dur = audio.shape[1] / SR
    secs = [bar["sec"] for bar in song.bars]
    layout = []
    for s in secs:
        if not layout or layout[-1][0] != s:
            layout.append([s, 0])
        layout[-1][1] += 1
    print(f"[done ] {base}: {dur:.1f}s, {lufs:.1f} LUFS, {song.nbars} bars "
          f"({' '.join(f'{s}:{n}' for s, n in layout)}), {time.time() - t0:.0f}s", flush=True)
    return base, dur, lufs


def main():
    ap = argparse.ArgumentParser(description="Генератор psytrance-музыки для ETS")
    ap.add_argument("--only", nargs="*", help="имена треков без расширения (MenuMusic EndGame_1 ...)")
    ap.add_argument("--jobs", type=int, default=1, help="сколько треков считать параллельно")
    ap.add_argument("--out-dir", help="писать .ogg сюда, а не в Assets (пробный прогон)")
    ap.add_argument("--wav-dir", help="дополнительно сохранить WAV (только для отладки, не в репозиторий)")
    ap.add_argument("--list", action="store_true", help="показать список треков и выйти")
    args = ap.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    specs = list(TRACKS)
    if args.only:
        wanted = set(args.only)
        specs = [s for s in specs if os.path.basename(s.path) in wanted]
        missing = wanted - {os.path.basename(s.path) for s in specs}
        if missing:
            sys.exit(f"Неизвестные треки: {', '.join(sorted(missing))}")
    if args.list:
        for s in specs:
            print(describe(s))
        return
    if args.jobs > 1:
        with ProcessPoolExecutor(max_workers=args.jobs) as ex:
            results = list(ex.map(render_track, specs, [args.out_dir] * len(specs), [args.wav_dir] * len(specs)))
    else:
        results = [render_track(s, args.out_dir, args.wav_dir) for s in specs]
    print("\nИтого:")
    for base, dur, lufs in results:
        print(f"  {base:36s} {int(dur // 60)}:{dur % 60:04.1f}  {lufs:.1f} LUFS")


if __name__ == "__main__":
    main()
