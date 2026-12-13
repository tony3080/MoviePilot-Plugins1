"""Durable media analysis and reversible sidecar publication."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading
import time
import uuid
import zlib

from .database import analysis_summary, file_identity, utc_now
from .file_hashes import FileHashCache
from . import intro_detection
from .media_info import VERSION as METADATA_VERSION, from_probe, render


_OUTPUT_LOCK = threading.RLock()


def compact(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def digest(data):
    return hashlib.sha256(data).hexdigest()


class AnalysisStopped(RuntimeError):
    pass


class MediaAnalysisService:
    def __init__(self, store, config, stop_event, logger):
        self.store, self.stop, self.logger = store, stop_event, logger
        self.enabled = bool(config.get("media_analysis_enabled", False))
        self.intro_enabled = bool(config.get("intro_detection_enabled", True))
        self.mappings = config.get("mediainfo_path_mappings") or []
        self.ffmpeg = str(config.get("mediainfo_ffmpeg") or "").strip() or shutil.which("ffmpeg") or ""
        self.ffprobe = str(config.get("mediainfo_ffprobe") or "").strip() or shutil.which("ffprobe") or ""
        self._fingerprint_available = None

    def log(self, text, warning=False):
        (self.logger.warning if warning else self.logger.info)("RSS一条龙：媒体分析：" + text)

    def status(self):
        return {
            "enabled": self.enabled, "intro_enabled": self.intro_enabled,
            "ffmpeg_available": bool(self.ffmpeg and Path(self.ffmpeg).is_file()),
            "ffprobe_available": bool(self.ffprobe and Path(self.ffprobe).is_file()),
            "intro_window_seconds": 600, "intro_minimum_episodes": 2,
            "path_mapping_count": len(self.mappings),
        }

    def _run(self, command, *, timeout=120, limit=4 * 1024 * 1024, valid=None):
        prefix = []
        if os.name != "nt":
            if shutil.which("nice"):
                prefix += [shutil.which("nice"), "-n", "10"]
            if shutil.which("ionice"):
                prefix += [shutil.which("ionice"), "-c", "3"]
        started = time.monotonic()
        with tempfile.TemporaryFile() as output, tempfile.TemporaryFile() as errors:
            process = subprocess.Popen(
                prefix + command, stdin=subprocess.DEVNULL, stdout=output, stderr=errors,
                creationflags=subprocess.BELOW_NORMAL_PRIORITY_CLASS if os.name == "nt" else 0,
            )
            try:
                next_check = 0.0
                while process.poll() is None:
                    if self.stop.wait(0.15):
                        raise AnalysisStopped("分析已停止")
                    now = time.monotonic()
                    if now - started > timeout:
                        raise TimeoutError(f"分析子进程超过 {timeout} 秒")
                    if now >= next_check:
                        next_check = now + 1
                        if valid is not None and not valid():
                            raise AnalysisStopped("卡片已删除或替换，放弃旧分析任务")
                        if os.fstat(output.fileno()).st_size > limit:
                            raise RuntimeError("分析输出超过安全大小")
                if process.returncode:
                    errors.seek(max(0, os.fstat(errors.fileno()).st_size - 1600))
                    raise RuntimeError(errors.read().decode("utf-8", "replace").strip()
                                       or f"分析子进程退出：{process.returncode}")
                if os.fstat(output.fileno()).st_size > limit:
                    raise RuntimeError("分析输出超过安全大小")
                output.seek(0)
                return output.read()
            finally:
                if process.poll() is None:
                    process.terminate()
                    try:
                        process.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait(timeout=3)

    def _audio_command(self, path, start=0, duration=600):
        if not self.ffmpeg:
            raise RuntimeError("未找到 FFmpeg")
        command = [self.ffmpeg, "-nostdin", "-v", "error", "-threads", "1"]
        if start:
            command += ["-ss", str(start)]
        command += [
            "-i", str(path), "-map", "0:a:0", "-t", str(min(duration, 600 - start)),
            "-vn", "-sn", "-dn", "-ac", "1", "-ar", "11025",
            "-c:a", "pcm_s16le", "-threads", "1",
        ]
        return command

    def _fingerprint(self, path, valid):
        # Algorithm 1 timing is fixed: 1365 samples/item and 28666 samples delay at 11025 Hz.
        command = self._audio_command(path) + [
            "-f", "chromaprint", "-algorithm", "1", "-fp_format", "raw", "pipe:1",
        ]
        data = self._run(command, limit=128 * 1024, valid=valid)
        if not data or len(data) % 4:
            raise RuntimeError("无效的 Chromaprint 音频指纹")
        return data

    def _summary(self, media_id, error="", *, file_index=None, token=None):
        with self.store.write_connection() as connection:
            current = connection.execute(
                """SELECT m.* FROM media_items m JOIN analysis_card_tokens t ON t.media_id=m.id
                   WHERE m.id=? AND (? IS NULL OR t.token=?)""", (media_id, token, token),
            ).fetchone()
            if current is None:
                return
            item = self.store._decode_row(current)
            saved = item["details"].setdefault("media_analysis", {})
            failures = saved.setdefault("metadata_errors", {})
            if file_index is not None:
                if error:
                    failures[str(file_index)] = str(error)[:1000]
                else:
                    failures.pop(str(file_index), None)
            mappings = [dict(row) for row in connection.execute(
                "SELECT file_index, inventory_exists FROM file_mappings WHERE media_id=?", (media_id,),
            )]
            rows = [dict(row) for row in connection.execute(
                """SELECT file_index, error, state, (json_extract(intro_json, '$.end') >
                   json_extract(intro_json, '$.start')) AS intro_ready
                   FROM media_analysis_links WHERE media_id=?""", (media_id,),
            )]
            summary = analysis_summary(item, mappings, rows, enabled=self.enabled, intro_enabled=self.intro_enabled)
            summary["updated_at"] = utc_now()
            connection.execute(
                """UPDATE media_items SET details_json=json_set(details_json, '$.media_analysis', json(?))
                   WHERE id=?""", (compact(summary), media_id),
            )

    def ensure(self, media_id, mapping, *, force_probe=False, include_intro=True, force_intro=False):
        if not self.enabled:
            return None
        token = self.store.analysis_token(media_id)
        if not token:
            raise AnalysisStopped("卡片已删除")
        try:
            return self._ensure(media_id, mapping, token, force_probe=force_probe,
                                include_intro=include_intro, force_intro=force_intro)
        except AnalysisStopped:
            raise
        except Exception as error:
            self._summary(media_id, str(error), file_index=mapping.get("file_index", 0), token=token)
            raise

    def _ensure(self, media_id, mapping, token, *, force_probe=False, include_intro=True, force_intro=False):
        valid = lambda: not self.stop.is_set() and self.store.analysis_token(media_id) == token
        started = time.monotonic()
        with FileHashCache._read_lock:
            if not valid():
                raise AnalysisStopped("分析已停止")
            path, stat, key = file_identity(mapping["current_source_path"])
            saved = self.store.get_analysis_file(key)
            item = self.store.get_media_item(media_id)
            group = self.store.analysis_group(item or {}, mapping)
            data = dict(saved) if saved else {}
            previous = next((row for row in self.store.list_analysis(media_id)
                             if int(row["file_index"]) == int(mapping.get("file_index", 0))
                             and row["identity_key"] == key), {})
            data["error"] = previous.get("error", "")
            if data.get("version") != intro_detection.VERSION:
                data.update(fingerprint=None, fingerprint_json="{}", version=intro_detection.VERSION)
            data["source_path"] = str(path)
            if not force_probe and data.get("probe_data") and data.get("metadata_version") == METADATA_VERSION:
                self.log(f"复用已保存媒体信息：{path.name}")
            else:
                probe = None
                if not force_probe and data.get("probe_data"):
                    try:
                        probe = json.loads(zlib.decompress(data["probe_data"]))
                    except (ValueError, zlib.error):
                        self.log(f"原始探测记录损坏，将重新探测：{path.name}", warning=True)
                if probe is not None:
                    self.log(f"从已保存原始数据更新媒体信息：{path.name}")
                else:
                    probe = self._probe(path, valid)
                base = from_probe(probe, str(path))
                if base[0]["MediaSourceInfo"]["Size"] != stat.st_size:
                    raise RuntimeError("媒体探测大小与文件不一致")
                data.update(
                    base_json=compact(base), metadata_version=METADATA_VERSION,
                    probe_data=zlib.compress(compact(probe).encode("utf-8"), level=6),
                    source_path=str(path),
                )
            if include_intro and self.intro_enabled and group and (force_intro or data.get("fingerprint") is None):
                source = json.loads(data["base_json"])[0]["MediaSourceInfo"]
                if any(stream["Type"] == "Audio" for stream in source["MediaStreams"]):
                    try:
                        self.log(f"提取前 600 秒音频指纹：{path.name}")
                        data["fingerprint"] = self._fingerprint(path, valid)
                        data["fingerprint_json"] = compact({
                            "algorithm": 1, "sample_rate": 11025, "step": intro_detection.STEP,
                            "delay": intro_detection.DELAY, "window_seconds": 600,
                        })
                        data["error"] = ""
                    except AnalysisStopped:
                        raise
                    except Exception as error:
                        if force_intro:
                            data["fingerprint"] = None
                        data["error"] = f"片头指纹提取失败：{error}"
                        self.log(data["error"], warning=True)
                elif force_intro:
                    data["fingerprint"] = None
                    data["error"] = "片头指纹提取失败：未找到音频轨道"
            if file_identity(path)[2] != key:
                raise RuntimeError("媒体分析期间文件发生变化")
            # Recognition can change during decoding: bind the completed result to its current mapping.
            latest = self.store.get_media_item(media_id)
            latest_mappings = self.store.list_file_mappings(
                (latest or {}).get("downloader_id"), (latest or {}).get("info_hash"),
                media_id=media_id,
            )
            current = next((row for row in latest_mappings
                            if int(row["file_index"]) == int(mapping.get("file_index", 0))), mapping)
            if file_identity(current["current_source_path"])[2] != key:
                raise AnalysisStopped("卡片文件映射已变化，放弃旧分析结果")
            if not self.store.save_analysis(media_id, token, current, key, data, reset_intro=force_intro):
                raise AnalysisStopped("卡片已删除或替换")
        self._summary(media_id, file_index=mapping.get("file_index", 0), token=token)
        self.log(f"媒体信息已保存：{path.name}，耗时 {time.monotonic() - started:.2f} 秒")
        return next((row for row in self.store.list_analysis(media_id)
                     if int(row["file_index"]) == int(mapping.get("file_index", 0))), None)

    def reextract(self, media_id, kind, progress=None):
        item = self.store.get_media_item(media_id)
        if not item:
            raise ValueError("媒体卡片不存在")
        if not self.enabled:
            raise ValueError("媒体分析尚未启用")
        if kind not in {"metadata", "intro"}:
            raise ValueError("无效的分析类型")
        if kind == "intro":
            if str(item.get("media_type") or "").lower() not in {"tv", "series", "电视剧", "剧集"}:
                raise ValueError("电影无需提取片头")
            if not self.intro_enabled:
                raise ValueError("尚未启用片头检测")
        token = self.store.analysis_token(media_id)
        mappings = self.store.list_file_mappings(
            item.get("downloader_id"), item.get("info_hash"), media_id=media_id,
        )
        if not mappings:
            raise ValueError("没有可分析的已保存文件映射")
        if kind == "intro" and any(not self.store.analysis_group(item, row) for row in mappings):
            raise ValueError("缺少剧集或季号，无法匹配片头")
        errors = []
        for index, mapping in enumerate(mappings):
            if self.stop.is_set() or self.store.analysis_token(media_id) != token:
                raise AnalysisStopped("卡片已删除、替换或分析已停止")
            if progress:
                progress(index, len(mappings), mapping["current_source_path"])
            try:
                row = self.ensure(media_id, mapping, force_probe=kind == "metadata",
                                  include_intro=kind == "intro", force_intro=kind == "intro")
                if kind == "intro" and row and row.get("error"):
                    errors.append({"file_index": int(mapping["file_index"]), "message": row["error"]})
            except AnalysisStopped:
                raise
            except Exception as error:
                errors.append({"file_index": int(mapping["file_index"]), "message": str(error)})
                self.log(f"手动提取失败：{mapping['current_source_path']}：{error}", warning=True)
        if kind == "intro":
            self.match_card(media_id)
        self._summary(media_id)
        summary = (self.store.get_media_item(media_id) or {}).get("details", {}).get("media_analysis", {})
        stage = summary.get(kind) or {}
        if stage.get("state") == "failed" and not errors:
            errors.append({"message": stage.get("error") or "分析失败"})
        return {
            "media_id": media_id, "kind": kind, "total": len(mappings),
            "succeeded": len(mappings) - sum("file_index" in row for row in errors),
            "failed": len(errors), "errors": errors, "summary": summary,
        }

    def _probe(self, path, valid):
        if not self.ffprobe:
            raise RuntimeError("未找到 FFprobe")
        self.log(f"开始提取媒体信息：{path}")
        raw = self._run([
            self.ffprobe, "-v", "error", "-probesize", "50000000",
            "-analyzeduration", "20000000", "-show_format", "-show_streams",
            "-show_chapters", "-show_program_version", "-show_library_versions",
            "-of", "json", str(path),
        ], timeout=90, valid=valid)
        return json.loads(raw)

    def precompute_file(self, media_id, path):
        item = self.store.get_media_item(media_id)
        if not item or item.get("state") in {"existing", "imported", "importing"}:
            return
        mappings = self.store.list_file_mappings(
            item.get("downloader_id"), item.get("info_hash"), media_id=media_id,
        )
        mapping = next((row for row in mappings
                        if row.get("current_source_path") == str(path)
                        and not row.get("inventory_exists")), None)
        if mapping:
            self.ensure(media_id, mapping)

    def finish_precompute(self, media_id):
        if self.enabled and self.intro_enabled:
            self.match_card(media_id)

    def _validate_comparison_input(self, row):
        if self.stop.is_set() or not self.store.analysis_token(row["media_id"]):
            raise AnalysisStopped("片头比较已停止或卡片已删除")
        if (row["version"] != intro_detection.VERSION or len(row["fingerprint"]) % 4
                or len(row["fingerprint"]) / 4 * intro_detection.STEP < 12):
            raise ValueError("片头指纹无效或长度不足")
        item = self.store.get_media_item(row["media_id"]) or {}
        failures = ((item.get("details") or {}).get("media_analysis") or {}).get("metadata_errors") or {}
        if (str(row["file_index"]) in failures
                or str(row.get("error") or "").startswith("片头指纹提取失败")):
            raise RuntimeError("比较对象的媒体信息或指纹尚未提取成功")
        mapping = json.loads(row["mapping_json"])
        if self.store.analysis_group(item, mapping) != row["group_key"]:
            raise AnalysisStopped("片头比较期间媒体识别已变化")
        if file_identity(mapping["current_source_path"])[2] != row["identity_key"]:
            raise RuntimeError("片头比较文件已变化")

    def match_card(self, media_id):
        if not self.intro_enabled:
            return
        rows = self.store.list_analysis(media_id)
        for left in rows:
            if self.stop.is_set():
                raise AnalysisStopped("分析已停止")
            if not left["group_key"] or not left["fingerprint"] or json.loads(left["intro_json"]):
                continue
            completed, failed, matched = 0, False, None
            left_item = self.store.get_media_item(left["media_id"]) or {}
            errors = ((left_item.get("details") or {}).get("media_analysis") or {}).get("metadata_errors") or {}
            if (str(left["file_index"]) in errors
                    or str(left.get("error") or "").startswith("片头指纹提取失败")):
                continue
            for right in self.store.analysis_peers(
                left["group_key"], left["identity_key"],
                candidate_filter=lambda right: intro_detection.compatible(left, right),
            ):
                with FileHashCache._read_lock:
                    try:
                        for side in (left, right):
                            self._validate_comparison_input(side)
                        options = intro_detection.candidates(left["fingerprint"], right["fingerprint"])
                        matched = None
                        for candidate in options:
                            def read_audio(side, start, duration):
                                row = left if side == "a" else right
                                path = json.loads(row["mapping_json"])["current_source_path"]
                                if file_identity(path)[2] != row["identity_key"]:
                                    raise RuntimeError("片头比较文件已变化")
                                pcm = self._run(
                                    self._audio_command(path, start, duration)
                                    + ["-f", "s16le", "pipe:1"],
                                    limit=5 * 1024 * 1024,
                                    valid=lambda: (
                                        self.store.analysis_token(left["media_id"])
                                        and self.store.analysis_token(right["media_id"])
                                    ),
                                )
                                if file_identity(path)[2] != row["identity_key"]:
                                    raise RuntimeError("片头比较期间文件发生变化")
                                if len(pcm) % 2 or len(pcm) < intro_detection.SAMPLE_RATE * 2:
                                    raise RuntimeError("片头比较音频为空、损坏或长度不足")
                                return pcm
                            matched = intro_detection.refine(candidate, read_audio)
                            if matched:
                                break
                        for side in (left, right):
                            self._validate_comparison_input(side)
                    except AnalysisStopped:
                        raise
                    except Exception as error:
                        failed = True
                        self.store.save_analysis_comparison_error(left, f"片头比较失败：{error}")
                        self.log(f"片头比较未完成：{error}", warning=True)
                        continue
                completed += 1
                if not matched:
                    continue
                for row, intro, peer in ((left, matched[0], right), (right, matched[1], left)):
                    intro["peer_identity"] = peer["identity_key"]
                    payload = render(json.loads(row["base_json"]), json.loads(row["mapping_json"]), intro)
                    if self.store.save_analysis_intro(row, intro, payload):
                        self._summary(row["media_id"])
                        self.log(
                            f"片头已保存：媒体={row['media_id']}，文件索引={row['file_index']}，"
                            f"{intro['start']:.3f}–{intro['end']:.3f} 秒，双集匹配"
                        )
                break
            if not matched and completed and not failed:
                if self.stop.is_set():
                    raise AnalysisStopped("分析已停止")
                self.store.save_analysis_comparison_error(left, "")
                payload = render(json.loads(left["base_json"]), json.loads(left["mapping_json"]), no_intro=True)
                if self.store.save_analysis_intro(left, {}, payload):
                    self.log(f"片头检测完成，未匹配到有效片头：媒体={left['media_id']}，"
                             f"文件索引={left['file_index']}，已比较 {completed} 集，已记录跳过重复检测")
        self._summary(media_id)

    def destination(self, inventory_path):
        source = Path(inventory_path)
        if not source.is_absolute() or ".." in source.parts:
            raise ValueError("STRM 目标路径无效")
        matches = []
        for mapping in self.mappings:
            root_text = str(mapping.get("strm_root") or "").strip()
            target_text = str(mapping.get("json_root") or "").strip()
            if not root_text or not target_text:
                continue
            root, target_root = Path(root_text), Path(target_text)
            if not root.is_absolute() or not target_root.is_absolute() or ".." in root.parts + target_root.parts:
                raise ValueError("STRM / JSON 映射必须使用绝对路径")
            try:
                relative = source.relative_to(root)
            except ValueError:
                continue
            if target_root == Path(target_root.anchor):
                raise ValueError("JSON 根目录不能是文件系统根目录")
            # Require the configured mount to exist; never create a missing mount as a local directory.
            resolved = target_root.resolve(strict=True)
            if not resolved.is_dir():
                raise ValueError("JSON 根目录不是目录")
            target = resolved / relative.with_name(relative.stem + "-mediainfo.json")
            target.resolve(strict=False).relative_to(resolved)
            matches.append((len(root.parts), resolved, target))
        if not matches:
            raise ValueError(f"STRM 路径未命中媒体信息目录映射：{source}")
        _, root, target = max(matches, key=lambda row: row[0])
        return root, target

    @staticmethod
    def _atomic_write(target, data):
        temporary = target.with_name("." + target.name + "." + uuid.uuid4().hex + ".tmp")
        try:
            with temporary.open("xb") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, target)
        finally:
            temporary.unlink(missing_ok=True)

    def prepare_import(self, media_id, mappings, operation_id):
        if not self.enabled:
            return
        mappings = [row for row in mappings if not row.get("inventory_exists")]
        failed_metadata = set()
        for mapping in mappings:
            try:
                self.ensure(media_id, mapping)
            except AnalysisStopped:
                raise
            except Exception as error:
                failed_metadata.add(int(mapping.get("file_index", 0)))
                self.log(f"入库媒体信息补算失败，将继续原入库流程：{error}", warning=True)
        self.match_card(media_id)
        rows = {row["file_index"]: row for row in self.store.list_analysis(media_id)}
        with _OUTPUT_LOCK:
            for mapping in mappings:
                row = rows.get(int(mapping.get("file_index", 0)))
                if row is None:
                    continue
                if file_identity(mapping["current_source_path"])[2] != row["identity_key"]:
                    raise RuntimeError("JSON 对应的源文件已变化")
                root, target = self.destination(mapping["inventory_path"])
                payload = render(
                    json.loads(row["base_json"]), mapping,
                    json.loads(row["intro_json"]) if self.intro_enabled else None,
                    no_intro=(self.intro_enabled and row["state"] == "no_intro"
                              and not row["error"] and row["file_index"] not in failed_metadata),
                )
                encoded = compact(payload).encode("utf-8")
                target.parent.mkdir(parents=True, exist_ok=True)
                target.parent.resolve(strict=True).relative_to(root)
                if target.is_symlink():
                    raise RuntimeError("JSON 目标不能是符号链接")
                previous = target.read_bytes() if target.exists() else None
                if previous is not None:
                    existing = json.loads(previous)
                    info = existing[0]["MediaSourceInfo"]
                    if info.get("Size") != payload[0]["MediaSourceInfo"].get("Size"):
                        raise RuntimeError(f"已有媒体信息与文件大小不一致，拒绝覆盖：{target}")
                    # Existing sidecars may contain trusted intro/credits markers or unknown fields.
                    self.log(f"保留已有 JSON：{target}")
                    continue
                self.store.stage_analysis_output(
                    operation_id, media_id, row["file_index"], str(target), digest(encoded), previous,
                )
                if self.stop.is_set() or not self.store.analysis_token(media_id):
                    raise AnalysisStopped("JSON 写入已停止")
                self._atomic_write(target, encoded)
                self.store.set_analysis_output_state(operation_id, str(target), "written")
                self.log(f"入库前已生成 JSON：{target}")

    def commit(self, media_id):
        with _OUTPUT_LOCK:
            for row in self.store.analysis_output_rows(media_id, ["staged", "written", "cleanup_pending"]):
                self.store.set_analysis_output_state(row["operation_id"], row["path"], "committed")

    def rollback(self, media_id, operation_id=None):
        with _OUTPUT_LOCK:
            item = self.store.get_media_item(media_id)
            mappings = self.store.list_file_mappings(
                (item or {}).get("downloader_id"), (item or {}).get("info_hash"), media_id=media_id,
            )
            uncertain = {
                int(row["file_index"]) for row in mappings
                if ((row.get("details") or {}).get("remote_upload") or {}).get("status")
                in {"starting", "active", "cleanup_pending"}
            }
            for row in self.store.analysis_output_rows(media_id, ["staged", "written", "cleanup_pending"]):
                if operation_id and row["operation_id"] != operation_id:
                    continue
                if int(row["file_index"]) in uncertain:
                    self.store.set_analysis_output_state(row["operation_id"], row["path"], "cleanup_pending")
                    self.log(f"上传结果尚不明确，暂缓清理 JSON：{row['path']}", warning=True)
                    continue
                target = Path(row["path"])
                try:
                    roots = [
                        Path(mapping["json_root"]).resolve(strict=True)
                        for mapping in self.mappings if mapping.get("json_root")
                    ]
                    if target.is_symlink() or not any(
                        target.resolve(strict=False).is_relative_to(root) for root in roots
                    ):
                        raise RuntimeError("JSON 清理路径未命中当前配置根目录")
                    if target.exists():
                        actual = target.read_bytes()
                        if digest(actual) != row["content_hash"]:
                            self.store.set_analysis_output_state(row["operation_id"], row["path"], "preserved")
                            self.log(f"JSON 已被其他操作修改，保留：{target}", warning=True)
                            continue
                        if row["previous_data"] is None:
                            target.unlink()
                        else:
                            self._atomic_write(target, row["previous_data"])
                    self.store.set_analysis_output_state(row["operation_id"], row["path"], "rolled_back")
                    self.log(f"已回退本次 JSON：{target}")
                except Exception as error:
                    self.store.set_analysis_output_state(row["operation_id"], row["path"], "cleanup_pending")
                    self.log(f"JSON 清理待重试：{error}", warning=True)

    def recover(self):
        if not self.enabled:
            return
        for media_id in {
            row["media_id"] for row in self.store.analysis_output_rows(
                states=["staged", "written", "cleanup_pending"],
            )
        }:
            item = self.store.get_media_item(media_id)
            if item and item.get("state") == "imported":
                self.commit(media_id)
            elif not item or item.get("state") != "importing":
                self.rollback(media_id)
