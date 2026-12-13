"""Convert ffprobe data to the MediaInfo sidecar format used by the library."""

from __future__ import annotations

import copy
from decimal import Decimal, InvalidOperation
from fractions import Fraction
import math
from pathlib import Path
import re


VERSION = 3
TICKS = 10_000_000
TEXT_SUBTITLES = {
    "subrip", "srt", "ass", "ssa", "webvtt", "mov_text", "text", "ttml",
    "microdvd", "subviewer", "subviewer1", "sami", "realtext", "mpl2",
}
LANGUAGES = {
    "zh": "Chinese", "zho": "Chinese", "chi": "Chinese",
    "en": "English", "eng": "English", "ja": "Japanese", "jpn": "Japanese",
    "ko": "Korean", "kor": "Korean", "fr": "French", "fra": "French", "fre": "French",
    "de": "German", "deu": "German", "ger": "German", "es": "Spanish", "spa": "Spanish",
    "pt": "Portuguese", "por": "Portuguese", "it": "Italian", "ita": "Italian",
    "ru": "Russian", "rus": "Russian", "ar": "Arabic", "ara": "Arabic",
    "ms": "Malay", "msa": "Malay", "may": "Malay", "th": "Thai", "tha": "Thai",
    "id": "Indonesian", "ind": "Indonesian", "vi": "Vietnamese", "vie": "Vietnamese",
    "tr": "Turkish", "tur": "Turkish", "sv": "Swedish", "swe": "Swedish",
    "nl": "Dutch", "nld": "Dutch", "dut": "Dutch", "da": "Danish", "dan": "Danish",
    "no": "Norwegian", "nor": "Norwegian", "fi": "Finnish", "fin": "Finnish",
    "pl": "Polish", "pol": "Polish", "cs": "Czech", "ces": "Czech", "cze": "Czech",
    "sk": "Slovak", "slk": "Slovak", "slo": "Slovak", "ro": "Romanian",
    "ron": "Romanian", "rum": "Romanian", "hu": "Hungarian", "hun": "Hungarian",
    "el": "Greek", "ell": "Greek", "gre": "Greek", "he": "Hebrew", "heb": "Hebrew",
    "hi": "Hindi", "hin": "Hindi", "uk": "Ukrainian", "ukr": "Ukrainian",
    "lt": "Lithuanian", "lit": "Lithuanian", "bg": "Bulgarian", "bul": "Bulgarian",
    "hr": "Croatian", "hrv": "Croatian", "sr": "Serbian", "srp": "Serbian",
    "ca": "Catalan", "cat": "Catalan", "fa": "Persian", "fas": "Persian", "per": "Persian",
    "ta": "Tamil", "tam": "Tamil", "te": "Telugu", "tel": "Telugu",
    "bn": "Bengali", "ben": "Bengali", "ur": "Urdu", "urd": "Urdu",
    "is": "Icelandic", "isl": "Icelandic", "ice": "Icelandic",
}


def number(value, default=0):
    try:
        result = float(value)
        return result if math.isfinite(result) else default
    except (TypeError, ValueError):
        return default


def ticks(value):
    try:
        return max(0, int(Decimal(str(value)) * TICKS))
    except (InvalidOperation, TypeError, ValueError, OverflowError):
        return 0


def positive(*values):
    return next((int(number(value)) for value in values if number(value) > 0), None)


def display_language(language, title=""):
    code = str(language or "").lower().replace("_", "-")
    base = code.split("-")[0]
    name = LANGUAGES.get(base)
    if not name and base not in {"", "und", "unk", "def"}:
        try:
            import pycountry
            entry = pycountry.languages.lookup(base)
            name = entry.name
        except (ImportError, LookupError):
            pass
    if name == "Chinese":
        # Only use explicit script information, never infer it from an audio track.
        if re.search(r"(?:hans|chs|simplified|简体|簡體)", f"{code} {title}", re.I):
            return "Chinese Simplified"
        if re.search(r"(?:hant|cht|traditional|繁体|繁體)", f"{code} {title}", re.I):
            return "Chinese Traditional"
    return name


def bit_depth(raw):
    known = positive(raw.get("bits_per_raw_sample"), raw.get("bits_per_sample"))
    if known:
        return known
    pixel = raw.get("pix_fmt") or ""
    match = re.fullmatch(r"(?:yuv\w*p|gbrap?|gray|yuva\w*p)(\d+)(?:le|be)", pixel)
    if match:
        return int(match[1])
    return {
        "p010le": 10, "p010be": 10, "p012le": 12, "p012be": 12,
        "p016le": 16, "p016be": 16, "rgb24": 8, "bgr24": 8,
        "rgba": 8, "bgra": 8, "rgb48le": 16, "rgb48be": 16,
        "yuv420p": 8, "yuv422p": 8, "yuv444p": 8, "yuvj420p": 8,
        "yuvj422p": 8, "yuvj444p": 8, "nv12": 8, "nv21": 8, "gray": 8,
    }.get(pixel)


def video_range(raw):
    side_data = raw.get("side_data_list") or []
    dovi = next((side for side in side_data
                 if "dovi" in str(side.get("side_data_type") or "").lower()), None)
    if dovi is not None:
        result = {"VideoRange": "DolbyVision", "ExtendedVideoType": "DolbyVision"}
        profile = dovi.get("dv_profile")
        compatible = dovi.get("dv_bl_signal_compatibility_id")
        if profile is not None and compatible is not None:
            profile, compatible = int(profile), int(compatible)
            descriptions = {
                (0, 2): "Profile 0.2 (SDR)", (1, 0): "Profile 1.0",
                (2, 2): "Profile 2.2 (SDR)", (3, 0): "Profile 3.0",
                (4, 2): "Profile 4.2 (SDR)", (5, 0): "Profile 5.0",
                (6, 1): "Profile 6.1 (HDR10 compatible)",
                (7, 6): "Profile 7.6 (Bluray)",
                (8, 1): "Profile 8.1 (HDR10 compatible)", (8, 2): "Profile 8.2 (SDR)",
                (8, 3): "Profile 8.3", (8, 4): "Profile 8.4 (HLG compatible)",
                (8, 5): "Profile 8.5", (9, 2): "Profile 9.2 (SDR)",
            }
            if (profile, compatible) not in descriptions:
                return result
            result["ExtendedVideoSubType"] = f"DoviProfile{profile}{compatible}"
            result["ExtendedVideoSubTypeDescription"] = descriptions[(profile, compatible)]
        return result
    types = " ".join(str(side.get("side_data_type") or "").lower() for side in side_data)
    transfer = raw.get("color_transfer")
    if "smpte2094-40" in types or "hdr10+" in types:
        name, kind, subtype = "HDR 10+", "Hdr10Plus", "Hdr10Plus0"
    elif transfer == "arib-std-b67":
        name, kind, subtype = "HLG", "HyperLogGamma", "HyperLogGamma"
    elif transfer == "smpte2084":
        name, kind, subtype = "HDR 10", "Hdr10", "Hdr10"
    else:
        return {"VideoRange": "SDR"} if transfer or raw.get("pix_fmt") else {}
    return {
        "VideoRange": name, "ExtendedVideoType": kind,
        "ExtendedVideoSubType": subtype, "ExtendedVideoSubTypeDescription": name,
    }


def convert_stream(raw):
    tags = raw.get("tags") or {}
    disposition = raw.get("disposition") or {}
    codec = raw.get("codec_name") or ""
    attached = bool(disposition.get("attached_pic"))
    kind = {
        "video": "EmbeddedImage" if attached else "Video",
        "audio": "Audio", "subtitle": "Subtitle", "attachment": "Attachment",
    }.get(raw.get("codec_type"))
    if not kind:
        return None
    result = {
        "IsInterlaced": raw.get("field_order") not in {
            None, "unknown", "progressive",
        },
        "IsDefault": bool(disposition.get("default")),
        "IsForced": bool(disposition.get("forced")),
        "IsHearingImpaired": bool(disposition.get("hearing_impaired")),
        "Type": kind, "Index": int(raw.get("index") or 0),
        "IsExternal": False,
        "IsTextSubtitleStream": kind == "Subtitle" and codec in TEXT_SUBTITLES,
        "SupportsExternalStream": kind == "Subtitle" and codec in TEXT_SUBTITLES,
        "Protocol": "File",
        "ExtendedVideoType": "None", "ExtendedVideoSubType": "None",
        "ExtendedVideoSubTypeDescription": "None",
    }
    if codec:
        result["Codec"] = {"hdmv_pgs_subtitle": "PGSSUB"}.get(codec, codec)
    if kind not in {"Attachment", "EmbeddedImage"}:
        result["AttachmentSize"] = 0
    elif positive(raw.get("extradata_size")):
        result["AttachmentSize"] = positive(raw.get("extradata_size"))
    for source, target in {
        "time_base": "TimeBase", "profile": "Profile", "width": "Width",
        "height": "Height", "display_aspect_ratio": "AspectRatio",
        "pix_fmt": "PixelFormat",
        "nal_length_size": "NalLengthSize", "color_transfer": "ColorTransfer",
        "color_primaries": "ColorPrimaries", "color_space": "ColorSpace",
        "channel_layout": "ChannelLayout", "channels": "Channels",
    }.items():
        value = raw.get(source)
        if value is not None and str(value) not in {"", "unknown", "N/A", "0:1"}:
            result[target] = value
    for source, target in {
        "level": "Level", "refs": "RefFrames",
    }.items():
        if number(raw.get(source), -1) >= 0:
            result[target] = int(number(raw[source]))
    for source, target in {
        "language": "Language", "title": "Title", "mimetype": "MimeType",
    }.items():
        if tags.get(source):
            result[target] = tags[source]
    language_name = display_language(tags.get("language"), tags.get("title", "") if kind == "Subtitle" else "")
    if language_name:
        result["DisplayLanguage"] = language_name
    if kind in {"Attachment", "EmbeddedImage"} and tags.get("filename"):
        result["Path"] = str(tags["filename"]).replace("\\", "/").rsplit("/", 1)[-1]
    codec_tag = raw.get("codec_tag_string")
    if codec_tag and codec_tag != "[0][0][0][0]":
        result["CodecTag"] = codec_tag
    for target, value in {
        "BitRate": positive(raw.get("bit_rate"), tags.get("BPS"), tags.get("BPS-eng")),
        "BitDepth": bit_depth(raw),
        "SampleRate": positive(raw.get("sample_rate")),
    }.items():
        if number(value) > 0:
            result[target] = int(number(value))
    if kind == "Video":
        result.update(video_range(raw))
        result["IsAnamorphic"] = raw.get("sample_aspect_ratio") not in {
            None, "N/A", "0:1", "1:1",
        }
        for source, target in (
            ("avg_frame_rate", "AverageFrameRate"),
            ("r_frame_rate", "RealFrameRate"),
        ):
            try:
                rate = round(float(Fraction(raw[source])), 6)
                if rate > 0:
                    result[target] = int(rate) if rate.is_integer() else rate
            except (KeyError, ValueError, ZeroDivisionError):
                pass
        if "AspectRatio" not in result and positive(raw.get("width")) and positive(raw.get("height")):
            try:
                sar = raw.get("sample_aspect_ratio") or "1:1"
                ratio = Fraction(raw["width"], raw["height"]) * Fraction(sar.replace(":", "/"))
                if ratio > 0:
                    result["AspectRatio"] = f"{ratio.numerator}:{ratio.denominator}"
            except (ValueError, ZeroDivisionError):
                pass
        result["DisplayTitle"] = " ".join(filter(None, [
            f"{raw['height']}p" if raw.get("height") else "",
            codec.upper(), result.get("VideoRange") if result.get("VideoRange") != "SDR" else "",
        ]))
    elif kind == "Audio":
        result["DisplayTitle"] = " ".join(filter(None, [
            language_name or tags.get("language"), codec.upper(), raw.get("profile"),
            raw.get("channel_layout") or (
                f"{raw['channels']} ch" if raw.get("channels") else ""
            ),
            "(默认)" if result["IsDefault"] else "",
        ]))
    elif kind == "Subtitle":
        result["SubtitleLocationType"] = "VideoSideData" if codec in {"eia_608", "eia_708"} else "InternalStream"
        result["DisplayTitle"] = " ".join(filter(None, [
            language_name or tags.get("language"), tags.get("title"), result.get("Codec", "").upper(),
        ]))
    else:
        result["DisplayTitle"] = tags.get("filename") or tags.get("title") or codec
    return result


def from_probe(probe, source_path):
    format_info = probe.get("format") or {}
    streams = [
        converted for raw in probe.get("streams") or []
        if (converted := convert_stream(raw)) is not None
    ]
    if not any(stream["Type"] == "Video" for stream in streams):
        raise ValueError("未发现正片视频轨道")
    chapters = []
    for raw in probe.get("chapters") or []:
        if number(raw.get("start_time"), -1) < 0:
            continue
        chapters.append({
            "StartPositionTicks": ticks(raw.get("start_time")),
            "Name": (raw.get("tags") or {}).get("title") or f"Chapter {len(chapters) + 1}",
            "ChapterIndex": len(chapters),
            "MarkerType": "Chapter",
        })
    source = {
        "Chapters": copy.deepcopy(chapters), "Protocol": "File", "Type": "Default",
        "Container": Path(source_path).suffix.lstrip(".").lower(),
        "Size": int(number(format_info.get("size"))),
        "Name": Path(source_path).stem, "IsRemote": True, "HasMixedProtocols": False,
        "SupportsTranscoding": True, "SupportsDirectStream": True,
        "SupportsDirectPlay": True, "IsInfiniteStream": False,
        "RequiresOpening": False, "RequiresClosing": False, "RequiresLooping": False,
        "SupportsProbing": False, "MediaStreams": streams, "Formats": [],
        "RequiredHttpHeaders": {}, "AddApiKeyToDirectStreamUrl": False,
        "ReadAtNativeFramerate": False,
    }
    duration = number(format_info.get("duration"))
    if duration <= 0:
        duration = max((number(stream.get("duration")) for stream in probe.get("streams") or []), default=0)
    if duration > 0:
        source["RunTimeTicks"] = ticks(duration)
    if number(format_info.get("bit_rate")) > 0:
        source["Bitrate"] = int(number(format_info["bit_rate"]))
    return [{"MediaSourceInfo": source, "Chapters": chapters}]


def render(base, mapping, intro=None, *, no_intro=False):
    result = copy.deepcopy(base)
    result[0].pop("ZeroFingerprintConfidence", None)
    source = result[0]["MediaSourceInfo"]
    source["Name"] = Path(
        mapping.get("new_rel") or mapping.get("inventory_path") or source["Name"]
    ).stem
    chapters = [
        entry for entry in result[0].get("Chapters") or []
        if entry.get("MarkerType") not in {"IntroStart", "IntroEnd"}
    ]
    if intro:
        start, end = number(intro.get("start")), number(intro.get("end"))
        limit = min(600, source.get("RunTimeTicks", 0) / TICKS)
        if not (0 <= start < end <= limit and end - start >= 12):
            raise ValueError("片头标记范围无效")
        chapters.extend([
            {"StartPositionTicks": ticks(start), "Name": "片头", "MarkerType": "IntroStart"},
            {"StartPositionTicks": ticks(end), "Name": "片头结束", "MarkerType": "IntroEnd"},
        ])
        result[0]["ZeroFingerprintConfidence"] = False
    elif no_intro:
        result[0]["ZeroFingerprintConfidence"] = True
    chapters.sort(key=lambda value: value["StartPositionTicks"])
    for index, entry in enumerate(chapters):
        entry["ChapterIndex"] = index
    result[0]["Chapters"] = chapters
    return result
