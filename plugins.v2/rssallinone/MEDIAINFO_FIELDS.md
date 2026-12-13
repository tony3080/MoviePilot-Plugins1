# 媒体信息字段覆盖

2026-11-19 从本地 JSON 库的 11 个分类各抽取 100 份，共 1,100 份。
覆盖电影、剧集、动漫、儿童剧、纪录片、综艺及演唱会。
按字段路径去重，合并得到 23 个媒体源字段、44 个轨道字段、4 个章节字段，
另有根级 `ZeroFingerprintConfidence`。这是一份已观察到的字段并集，
不是所有未来格式或未来 Emby 版本的字段上限。

## 媒体源字段

| 字段 | 来源或规则 |
| --- | --- |
| Container | 实际源文件容器扩展名 |
| Size | FFprobe format.size，与实际文件大小核对 |
| Name | 保存时的媒体名称；输出时绑定当前命名映射 |
| RunTimeTicks | format.duration；缺失时使用可用的轨道时长 |
| Bitrate | format.bit_rate，可用时输出 |
| MediaStreams | 逐条转换视频、音频、字幕、封面和附件轨道 |
| Chapters | 媒体自带章节 |
| Protocol、Type | 与现有 JSON 相同的 File / Default 格式约定 |
| IsRemote、HasMixedProtocols | 云端播放 sidecar 的来源约定 |
| SupportsTranscoding、SupportsDirectStream、SupportsDirectPlay | 保持既有 sidecar 能力标志 |
| SupportsProbing | 与官方示例一致，固定 false；不作为是否完成探测的标志 |
| IsInfiniteStream、RequiresOpening、RequiresClosing、RequiresLooping | 保持既有文件播放模式 |
| Formats、RequiredHttpHeaders | 保持既有空列表 / 空字典格式 |
| AddApiKeyToDirectStreamUrl、ReadAtNativeFramerate | 保持既有文件播放标志 |

## 轨道字段

| 字段组 | 字段 |
| --- | --- |
| 身份和来源 | Type、Index、Codec、CodecTag、Protocol、IsExternal、SupportsExternalStream |
| 名称和语言 | Title、Language、DisplayLanguage、DisplayTitle |
| 视频参数 | Width、Height、AspectRatio、PixelFormat、Profile、Level、RefFrames、NalLengthSize、TimeBase |
| 视频显示 | IsInterlaced、IsAnamorphic、AverageFrameRate、RealFrameRate |
| 色彩及 HDR | ColorTransfer、ColorPrimaries、ColorSpace、VideoRange、ExtendedVideoType、ExtendedVideoSubType、ExtendedVideoSubTypeDescription |
| 音频及通用参数 | BitRate、BitDepth、SampleRate、Channels、ChannelLayout |
| 轨道标志 | IsDefault、IsForced、IsHearingImpaired |
| 字幕 | IsTextSubtitleStream、SubtitleLocationType |
| 附件 | Path、MimeType、AttachmentSize |

- 可选参数有值才输出，不用 0、空字符串或其他文件的数值补齐未知参数。
- 码率读取轨道 bit_rate、BPS 或 BPS-eng；位深优先使用探测值，
  常见像素格式可可靠推导时才使用推导值。
- 语言码保留原值；生成可识别语言的英文显示名。中文字幕仅在语言或标题
  明确标出简繁体时区分；不根据音频标题推断简繁体。未知语言不伪造显示名。
- PGS 使用现有 JSON 的 PGSSUB 名称。EIA-608/708 使用 VideoSideData，
  普通内封字幕使用 InternalStream；不读取未保存映射的外置字幕文件。
- 内封 SRT、ASS、SSA、WebVTT 等已知文本字幕的 IsTextSubtitleStream 和
  SupportsExternalStream 为 true，表示可独立输出字幕；IsExternal 仍为 false。
  PGS、VobSub、DVB、XSUB 图形字幕、EIA 视频侧数据及未知类型不标为支持独立输出，
  视频、音频、封面和附件也保持 false。
- 字体等附件使用探测得到的文件名、MIME 类型和 extradata_size；
  缺少附件大小时省略，不把它虚报为零。
- HDR10、HDR10+、HLG 和 Dolby Vision 分别输出对应类型；
  杜比视界子类型由 profile 与兼容性标识确定，不把 dv_level 当作兼容性标识。
  未知子类型不构造 Emby 不支持的枚举名称。
- 未由 FFprobe 返回的动态 HDR、Atmos 等扩展信息不凭标题猜测，
  已返回的所有原始 side_data、tags 仍完整保存在探测结果中。

## 章节和检测结果

`StartPositionTicks`、`Name`、`ChapterIndex`、`MarkerType` 四个章节字段全部支持。
普通章节标记为 Chapter，实际检测成功后才添加 IntroStart / IntroEnd。
电影不自动检测片头；不把章节名字猜成片头或片尾。

`ZeroFingerprintConfidence` 是检测结果，不是可从媒体文件直接提取的属性。
有实际片头匹配时输出 false。
同季不同集、有效且兼容的音频指纹已正常完成比较，本轮无比较异常且未匹配时，
输出 true，表示检测完成但没有匹配，并避免 Strm Assistant 重复提取声纹。
单集、无比较对象、未启用检测、失败、超时或中断时省略，不冒充正常检测完成。
片尾未检测时不伪造片尾标记。

## 原始结果与兼容升级

- 保存 FFprobe 返回的完整 format、streams、chapters、tags、side_data、
  程序版本和库版本，也保留尚未映射到 sidecar 的未知字段。
- 原始 JSON 使用 zlib 压缩，在 media_analysis_files 中按文件身份保存一份；
  卡片列表不读取或返回这份数据。
- 媒体信息转换版本与音频指纹版本独立。修改输出规则时优先从已保存的原始
  结果重新转换，不重新读盘，不重新计算 SHA1 或已有有效片头指纹。
- 旧记录缺少原始探测结果时，在下次正常分析或入库调用中补做一次探测，
  继续保留同一文件已有指纹和片头关联，不进行全库补算。
- 已存在的 JSON 仍沿用原保护规则，不在升级时批量覆盖，避免破坏原有检测结果
  或未知字段；入库前生成的新文件使用扩充后的转换规则。
