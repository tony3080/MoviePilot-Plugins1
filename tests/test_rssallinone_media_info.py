"""Optional-field and type contracts from the library's sidecar field union."""

import importlib.util
from pathlib import Path
import unittest


PLUGIN = Path(__file__).resolve().parents[1] / "plugins.v2/rssallinone/media_info.py"
spec = importlib.util.spec_from_file_location("rss_media_info_contract", PLUGIN)
info = importlib.util.module_from_spec(spec)
spec.loader.exec_module(info)


class MediaInfoTest(unittest.TestCase):
    def video(self, **changes):
        return {
            "index": 0, "codec_type": "video", "codec_name": "hevc", "width": 3840,
            "height": 2160, "pix_fmt": "yuv420p10le", "field_order": "progressive",
            **changes,
        }

    def test_hdr10_and_dovi_use_compatible_sidecar_types_not_dovi_level(self):
        hdr = info.convert_stream(self.video(color_transfer="smpte2084"))
        self.assertEqual(hdr["VideoRange"], "HDR 10")
        self.assertEqual(hdr["ExtendedVideoType"], "Hdr10")
        self.assertEqual(hdr["BitDepth"], 10)
        dovi = info.convert_stream(self.video(side_data_list=[{
            "side_data_type": "DOVI configuration record", "dv_profile": 8,
            "dv_level": 6, "dv_bl_signal_compatibility_id": 1,
        }]))
        self.assertEqual(dovi["VideoRange"], "DolbyVision")
        self.assertEqual(dovi["ExtendedVideoSubType"], "DoviProfile81")
        self.assertEqual(dovi["ExtendedVideoSubTypeDescription"], "Profile 8.1 (HDR10 compatible)")
        self.assertIn("DolbyVision", dovi["DisplayTitle"])
        unknown = info.convert_stream(self.video(side_data_list=[{
            "side_data_type": "DOVI configuration record", "dv_profile": 99,
            "dv_bl_signal_compatibility_id": 9,
        }]))
        self.assertEqual(unknown["ExtendedVideoSubType"], "None")

    def test_hlg_and_hdr10plus_do_not_collapse_into_hdr10(self):
        hlg = info.convert_stream(self.video(color_transfer="arib-std-b67"))
        self.assertEqual(hlg["ExtendedVideoType"], "HyperLogGamma")
        plus = info.convert_stream(self.video(side_data_list=[{
            "side_data_type": "HDR Dynamic Metadata SMPTE2094-40 (HDR10+)",
        }]))
        self.assertEqual(plus["ExtendedVideoSubType"], "Hdr10Plus0")

    def test_audio_subtitle_caption_and_attachment_fields(self):
        audio = info.convert_stream({
            "index": 1, "codec_type": "audio", "codec_name": "dts", "profile": "DTS-HD MA",
            "sample_rate": "48000", "channels": 6, "channel_layout": "5.1",
            "bits_per_raw_sample": "0", "bits_per_sample": 24, "bit_rate": "0",
            "tags": {"language": "chi", "BPS-eng": "1523000"},
        })
        self.assertEqual(audio["DisplayLanguage"], "Chinese")
        self.assertEqual(audio["BitDepth"], 24)
        self.assertEqual(audio["BitRate"], 1523000)
        self.assertEqual(audio["SampleRate"], 48000)
        subtitle = info.convert_stream({
            "codec_type": "subtitle", "codec_name": "hdmv_pgs_subtitle",
            "tags": {"language": "zho", "title": "繁體中文"},
            "disposition": {"default": 1, "forced": 1, "hearing_impaired": 1},
        })
        self.assertEqual(subtitle["Codec"], "PGSSUB")
        self.assertEqual(subtitle["DisplayLanguage"], "Chinese Traditional")
        self.assertFalse(subtitle["IsTextSubtitleStream"])
        self.assertTrue(subtitle["IsHearingImpaired"])
        caption = info.convert_stream({"codec_type": "subtitle", "codec_name": "eia_608"})
        self.assertEqual(caption["SubtitleLocationType"], "VideoSideData")
        font = info.convert_stream({
            "codec_type": "attachment", "codec_name": "ttf", "extradata_size": 864892,
            "tags": {"filename": "fonts/example.ttf", "mimetype": "application/x-truetype-font"},
        })
        self.assertEqual(font["AttachmentSize"], 864892)
        self.assertEqual(font["Path"], "example.ttf")
        self.assertEqual(font["MimeType"], "application/x-truetype-font")

    def test_absent_or_invalid_optional_values_are_not_fabricated(self):
        row = info.convert_stream({"codec_type": "audio", "codec_name": "aac",
                                   "bit_rate": "N/A", "sample_rate": "NaN", "level": -99})
        for key in ("BitRate", "BitDepth", "SampleRate", "Language", "DisplayLanguage", "Level"):
            self.assertNotIn(key, row)
        attachment = info.convert_stream({"codec_type": "attachment"})
        self.assertNotIn("AttachmentSize", attachment)
        self.assertNotIn("Codec", attachment)
        self.assertIsNone(info.display_language("und"))
        self.assertEqual(info.display_language("zh-Hans"), "Chinese Simplified")
        self.assertEqual(info.ticks("Infinity"), 0)

    def test_internal_subtitle_external_delivery_depends_on_codec(self):
        for codec in ("subrip", "srt", "ass", "ssa", "webvtt", "mov_text", "ttml"):
            with self.subTest(codec=codec):
                stream = info.convert_stream({"codec_type": "subtitle", "codec_name": codec})
                self.assertTrue(stream["IsTextSubtitleStream"])
                self.assertTrue(stream["SupportsExternalStream"])
                self.assertFalse(stream["IsExternal"])
                self.assertEqual(stream["SubtitleLocationType"], "InternalStream")
        for codec in ("hdmv_pgs_subtitle", "dvd_subtitle", "dvb_subtitle", "xsub",
                      "eia_608", "eia_708", "unknown"):
            with self.subTest(codec=codec):
                stream = info.convert_stream({"codec_type": "subtitle", "codec_name": codec})
                self.assertFalse(stream["IsTextSubtitleStream"])
                self.assertFalse(stream["SupportsExternalStream"])
                self.assertFalse(stream["IsExternal"])
                self.assertEqual(stream["SubtitleLocationType"],
                                 "VideoSideData" if codec.startswith("eia_") else "InternalStream")
        for kind in ("video", "audio", "attachment"):
            with self.subTest(kind=kind):
                stream = info.convert_stream({"codec_type": kind, "codec_name": "ass"})
                self.assertFalse(stream["IsTextSubtitleStream"])
                self.assertFalse(stream["SupportsExternalStream"])

    def test_chapters_have_explicit_markers_and_unknown_confidence_is_omitted(self):
        base = info.from_probe({
            "format": {"size": "1234", "duration": "1800", "bit_rate": "120000"},
            "streams": [self.video()],
            "chapters": [{"start_time": "1.25", "tags": {"title": "Main"}}],
        }, "/media/test.mkv")
        self.assertEqual(base[0]["Chapters"][0], {
            "StartPositionTicks": 12500000, "Name": "Main",
            "ChapterIndex": 0, "MarkerType": "Chapter",
        })
        self.assertNotIn("ZeroFingerprintConfidence", base[0])
        self.assertIs(base[0]["MediaSourceInfo"]["SupportsProbing"], False)
        self.assertEqual(base[0]["MediaSourceInfo"]["RunTimeTicks"], 18000000000)
        with_intro = info.render(base, {}, {"start": 20, "end": 80})
        self.assertFalse(with_intro[0]["ZeroFingerprintConfidence"])
        self.assertEqual(len(with_intro[0]["Chapters"]), 3)
        self.assertEqual(len(base[0]["Chapters"]), 1)

    def test_stream_field_union_matches_all_observed_optional_fields(self):
        video = self.video(
            profile="Main 10", level=153, refs=1, display_aspect_ratio="16:9",
            time_base="1/1000", avg_frame_rate="24000/1001", r_frame_rate="24000/1001",
            color_transfer="smpte2084", color_primaries="bt2020", color_space="bt2020nc",
            nal_length_size="4", codec_tag_string="hvc1", bit_rate="8000000",
        )
        audio = {"codec_type": "audio", "codec_name": "aac", "channels": 2,
                 "channel_layout": "stereo", "sample_rate": "48000"}
        subtitle = {"codec_type": "subtitle", "codec_name": "ass",
                    "tags": {"title": "简体", "language": "chi"}}
        font = {"codec_type": "attachment", "codec_name": "ttf", "extradata_size": 100,
                "tags": {"filename": "a.ttf", "mimetype": "font/ttf"}}
        keys = set().union(*(info.convert_stream(row).keys() for row in [video, audio, subtitle, font]))
        observed = set("""AspectRatio AttachmentSize AverageFrameRate BitDepth BitRate ChannelLayout
            Channels Codec CodecTag ColorPrimaries ColorSpace ColorTransfer DisplayLanguage DisplayTitle
            ExtendedVideoSubType ExtendedVideoSubTypeDescription ExtendedVideoType Height Index IsAnamorphic
            IsDefault IsExternal IsForced IsHearingImpaired IsInterlaced IsTextSubtitleStream Language Level
            MimeType NalLengthSize Path PixelFormat Profile Protocol RealFrameRate RefFrames SampleRate
            SubtitleLocationType SupportsExternalStream TimeBase Title Type VideoRange Width""".split())
        self.assertEqual(keys, observed)

    def test_no_intro_flag_requires_explicit_completed_result(self):
        base = info.from_probe({
            "format": {"size": "1234", "duration": "1800"},
            "streams": [self.video()],
        }, "/media/test.mkv")
        negative = info.render(base, {}, no_intro=True)
        self.assertIs(negative[0]["ZeroFingerprintConfidence"], True)
        self.assertEqual(negative[0]["Chapters"], [])
        self.assertNotIn("ZeroFingerprintConfidence", info.render(negative, {})[0])
        matched = info.render(base, {}, {"start": 20, "end": 80}, no_intro=True)
        self.assertIs(matched[0]["ZeroFingerprintConfidence"], False)


if __name__ == "__main__":
    unittest.main()
