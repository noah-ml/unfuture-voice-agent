import time

import numpy as np

from app.session import AudioClock
from app.tts import TempoStretcher

RATE = 24000


def tone(seconds: float) -> bytes:
    t = np.arange(int(RATE * seconds)) / RATE
    return (0.3 * np.sin(2 * np.pi * 220 * t) * 32767).astype(np.int16).tobytes()


def run(stretcher: TempoStretcher, pcm: bytes, piece: int) -> bytes:
    out = b"".join(stretcher.feed(pcm[i:i + piece]) for i in range(0, len(pcm), piece))
    return out + stretcher.flush()


def test_tempo_makes_audio_shorter_by_the_factor_without_losing_the_end():
    pcm = tone(3.0)
    out = run(TempoStretcher(1.16), pcm, piece=4801)  # odd piece size: splits samples in half
    assert len(out) % 2 == 0
    expected = len(pcm) / 2 / 1.16          # samples after speeding up
    got = len(out) / 2
    assert expected <= got <= expected + 0.1 * RATE   # nothing cut off, at most 100 ms extra silence


def test_tempo_1_passes_audio_through_unchanged():
    pcm = tone(0.5)
    assert run(TempoStretcher(1.0), pcm, piece=1001) == pcm


def test_tempo_is_fast_enough_for_live_audio():
    pcm = tone(5.0)
    start = time.perf_counter()
    run(TempoStretcher(1.16), pcm, piece=4800)
    assert time.perf_counter() - start < 1.0  # 5 s of audio must take far less than 5 s


def test_clock_maps_audio_time_to_arrival_time():
    clock = AudioClock(16000)
    clock.add(1600)                       # 800 samples = 50 ms
    first = clock.marks[-1][1]
    clock.add(1600)
    second = clock.marks[-1][1]
    # sample 1200 (75 ms) is in the second piece, 25 ms before that piece's end
    assert abs(clock.wall_time(0.075) - (second - 0.025)) < 1e-9
    assert abs(clock.wall_time(0.05) - first) < 1e-9
