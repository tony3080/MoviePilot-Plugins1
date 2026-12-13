"""Bounded audio-fingerprint matching with waveform verification."""

from __future__ import annotations

from collections import Counter, defaultdict
import json
import re


SAMPLE_RATE = 11025
STEP = 1365 / SAMPLE_RATE
DELAY = 28666 / SAMPLE_RATE
WINDOW_SECONDS = 600
VERSION = 1


def numpy():
    import numpy as np
    return np


def runs(mask):
    np = numpy()
    edges = np.flatnonzero(np.diff(np.r_[False, mask, False].astype(np.int8)))
    return list(zip(edges[::2], edges[1::2]))


def candidates(left_bytes, right_bytes):
    np = numpy()
    left = np.frombuffer(left_bytes, dtype="<u4")
    right = np.frombuffer(right_bytes, dtype="<u4")
    buckets_a, buckets_b = defaultdict(list), defaultdict(list)
    for index, value in enumerate(left >> np.uint32(20)):
        buckets_a[int(value)].append(index)
    for index, value in enumerate(right >> np.uint32(20)):
        buckets_b[int(value)].append(index)
    votes = Counter()
    for key in buckets_a.keys() & buckets_b.keys():
        a, b = buckets_a[key], buckets_b[key]
        if len(a) <= 60 and len(b) <= 60:
            votes.update(j - i for i in a for j in b)
    offsets = []
    for offset, count in votes.most_common(120):
        if count >= 12 and all(abs(offset - old) > 2 for old in offsets):
            offsets.append(offset)
            if len(offsets) >= 20:
                break
    found = []
    lookup = np.array([bin(value).count("1") for value in range(256)], dtype=np.uint8)
    for offset in offsets:
        for delta in range(offset - 1, offset + 2):
            a, b = max(0, -delta), max(0, delta)
            length = min(len(left) - a, len(right) - b)
            if length * STEP < 12:
                continue
            xor = (left[a:a + length] ^ right[b:b + length]).astype("<u4")
            distance = lookup[xor.view(np.uint8).reshape(-1, 4)].sum(axis=1)
            good = np.convolve(distance, np.ones(15) / 15, mode="same") <= 7
            for start, end in runs(~good):
                if start > 0 and end < length and end - start <= 8:
                    good[start:end] = True
            for start, end in runs(good):
                duration = (int(end) - int(start)) * STEP
                if not 12 <= duration <= 180:
                    continue
                entry = {
                    "a_start": (a + int(start)) * STEP + DELAY / 2,
                    "a_end": (a + int(end)) * STEP + DELAY / 2,
                    "b_start": (b + int(start)) * STEP + DELAY / 2,
                    "b_end": (b + int(end)) * STEP + DELAY / 2,
                    "distance": float(np.mean(distance[start:end])),
                    "duration": duration,
                }
                if not any(abs(old["a_start"] - entry["a_start"]) < 3
                           and abs(old["b_start"] - entry["b_start"]) < 3
                           and abs(old["duration"] - duration) < 3 for old in found):
                    found.append(entry)
    return sorted(found, key=lambda row: (-row["duration"], row["distance"]))[:3]


def correlate(template, signal):
    np = numpy()
    template = template - np.mean(template)
    length = len(template)
    if length < SAMPLE_RATE or len(signal) < length:
        return 0, 0.0
    size = 1 << (len(signal) + length - 2).bit_length()
    convolution = np.fft.irfft(
        np.fft.rfft(signal, size) * np.fft.rfft(template[::-1], size), size,
    )[length - 1:len(signal)]
    sums = np.r_[0.0, np.cumsum(signal)]
    squares = np.r_[0.0, np.cumsum(signal * signal)]
    variance = np.maximum(
        squares[length:] - squares[:-length]
        - (sums[length:] - sums[:-length]) ** 2 / length, 1e-12,
    )
    coefficients = convolution / np.sqrt(max(float(np.sum(template * template)), 1e-12) * variance)
    index = int(np.argmax(coefficients))
    return index, float(coefficients[index])


def refine(candidate, read_audio):
    """Read two short contexts, never full episodes or audio beyond minute ten."""
    np = numpy()
    origins, audio = [], []
    for side in ("a", "b"):
        start = max(0.0, candidate[side + "_start"] - 8)
        end = min(WINDOW_SECONDS, candidate[side + "_end"] + 8)
        origins.append(start)
        audio.append(np.frombuffer(read_audio(side, start, end - start), dtype="<i2").astype(np.float64))
    middle = (candidate["a_start"] + candidate["a_end"]) / 2
    template_start = round((middle - 4 - origins[0]) * SAMPLE_RATE)
    template = audio[0][template_start:template_start + 8 * SAMPLE_RATE]
    index, score = correlate(template, audio[1])
    if score < 0.90:
        return None
    offset = origins[1] + index / SAMPLE_RATE - (origins[0] + template_start / SAMPLE_RATE)
    shift = round((origins[0] + offset - origins[1]) * SAMPLE_RATE)
    begin = max(0, -shift)
    end = min(len(audio[0]), len(audio[1]) - shift)
    window, hop = round(0.25 * SAMPLE_RATE), round(0.05 * SAMPLE_RATE)
    if end - begin < 12 * SAMPLE_RATE:
        return None
    a, b = audio[0][begin:end], audio[1][begin + shift:end + shift]
    starts = np.arange(0, len(a) - window + 1, hop)
    def window_sums(values):
        cumulative = np.r_[0.0, np.cumsum(values)]
        return cumulative[starts + window] - cumulative[starts]
    sum_a, sum_b = window_sums(a), window_sums(b)
    var_a = np.maximum(window_sums(a * a) - sum_a ** 2 / window, 1e-12)
    var_b = np.maximum(window_sums(b * b) - sum_b ** 2 / window, 1e-12)
    coefficients = (window_sums(a * b) - sum_a * sum_b / window) / np.sqrt(var_a * var_b)
    good = (coefficients > 0.90) & (np.sqrt(var_a / window) > 25)
    for start, stop in runs(~good):
        if start > 0 and stop < len(good) and stop - start <= 5:
            good[start:stop] = True
    segments = []
    for start, stop in runs(good):
        lo = origins[0] + (begin + starts[start]) / SAMPLE_RATE
        hi = origins[0] + (begin + starts[stop - 1] + window) / SAMPLE_RATE
        if 12 <= hi - lo <= 180 and lo <= middle <= hi:
            segments.append((lo, hi))
    if not segments:
        return None
    start, end = max(segments, key=lambda pair: pair[1] - pair[0])
    if start + offset < 0 or end + offset > WINDOW_SECONDS:
        return None
    return (
        {"start": round(start, 3), "end": round(end, 3), "correlation": round(score, 6)},
        {"start": round(start + offset, 3), "end": round(end + offset, 3),
         "correlation": round(score, 6)},
    )


def episode(row):
    mapping = json.loads(row["mapping_json"])
    match = re.search(r"S(\d+)E(\d+)", mapping.get("new_rel") or "", re.I)
    return tuple(map(int, match.groups())) if match else None


def compatible(left, right):
    if left["identity_key"] == right["identity_key"]:
        return False
    if episode(left) is None or episode(right) is None or episode(left) == episode(right):
        return False
    def signature(row):
        streams = json.loads(row["base_json"])[0]["MediaSourceInfo"]["MediaStreams"]
        video = next((s for s in streams if s["Type"] == "Video"), {})
        audio = next((s for s in streams if s["Type"] == "Audio"), {})
        return tuple(video.get(k) for k in ("Codec", "Width", "Height")), tuple(
            audio.get(k) for k in ("Codec", "Channels", "SampleRate")
        )
    return signature(left) == signature(right)
