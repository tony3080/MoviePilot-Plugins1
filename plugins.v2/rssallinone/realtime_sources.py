"""Recover completed hardlink sources from their persisted file identities."""

from __future__ import annotations

import copy
import os
from pathlib import Path
from typing import Any, Dict, List, Sequence, Tuple

from .database import SQLiteStore, utc_now


REALTIME_SOURCE_REQUIRED = "实时硬链接尚未成功，不能使用 qB 下载原文件入库"


def reuse_realtime_hardlinks(
    mappings: Sequence[Dict[str, Any]],
    record: Dict[str, Any],
) -> Tuple[List[Dict[str, Any]], str, Dict[str, Any]]:
    """Validate exact recorded targets without creating links or guessing paths."""

    if record.get("state") != "linked" or not mappings or not record.get("files"):
        raise ValueError("缺少完整的实时硬链接成功记录")

    def absolute(value: object) -> Path:
        path = Path(str(value or "").strip()).expanduser()
        if not str(value or "").strip() or not path.is_absolute():
            raise ValueError("实时硬链接记录包含无效的绝对路径")
        return path

    source_root = absolute(record.get("source_root")).resolve(strict=False)
    link_root = absolute(record.get("link_root")).resolve(strict=True)
    if source_root == link_root:
        raise ValueError("实时硬链接源根目录和目标根目录不能相同")
    recorded_files = {}
    for row in record["files"]:
        index = int(row["file_index"])
        if index in recorded_files:
            raise ValueError("实时硬链接记录包含重复文件索引")
        recorded_files[index] = row

    updated = copy.deepcopy(list(mappings))
    seen = set()
    for mapping in updated:
        index = int(mapping["file_index"])
        if index in seen or index not in recorded_files:
            raise ValueError("实时硬链接记录与当前文件索引不匹配")
        seen.add(index)
        saved = recorded_files[index]
        source = absolute(saved.get("source")).resolve(strict=False)
        source.relative_to(source_root)
        target_input = absolute(saved.get("target"))
        if target_input.is_symlink():
            raise ValueError(f"实时硬链接目标不能是符号链接：{target_input}")
        target = target_input.resolve(strict=True)
        target.relative_to(link_root)
        if not target.is_file():
            raise ValueError(f"实时硬链接目标不是普通文件：{target}")
        expected_size = int(mapping.get("file_size") or 0)
        if expected_size > 0 and target.stat().st_size != expected_size:
            raise ValueError(f"实时硬链接目标大小与保存记录不一致：{target}")

        current = absolute(mapping.get("current_source_path")).resolve(strict=False)
        if current.is_file():
            if not os.path.samefile(current, target):
                raise ValueError(f"实时硬链接目标已不再指向当前源文件：{target}")
        elif current not in {source, target}:
            raise ValueError("当前源路径与实时硬链接记录不匹配")
        # qB may have removed the original after successful completion.
        if source.exists() and not os.path.samefile(source, target):
            raise ValueError(f"实时硬链接目标已不再指向原始源文件：{target}")
        try:
            current.relative_to(source_root)
            qb_source = current
        except ValueError:
            qb_source = source
        mapping["current_source_path"] = str(target)
        mapping_details = dict(mapping.get("details") or {})
        mapping_details.update({
            "qb_source_path": str(qb_source),
            "realtime_hardlink_path": str(target),
            "realtime_hardlink_reused": True,
        })
        mapping["details"] = mapping_details

    if seen != set(recorded_files):
        raise ValueError("实时硬链接记录未覆盖完整的当前文件清单")
    content = absolute(record.get("content_path")).resolve(strict=False)
    content.relative_to(link_root)
    for mapping in updated:
        target = Path(mapping["current_source_path"])
        if target != content:
            target.relative_to(content)
    verified = copy.deepcopy(record)
    updated_by_index = {int(mapping["file_index"]): mapping for mapping in updated}
    for row in verified["files"]:
        mapping = updated_by_index[int(row["file_index"])]
        row["source"] = mapping["details"]["qb_source_path"]
        row["reused"] = True
    verified.update({
        "created_count": 0, "reused_count": len(updated), "verified_at": utc_now(),
    })
    return updated, str(content), verified


def restore_realtime_source(store: SQLiteStore, item: Dict[str, Any]) -> bool:
    """Repair lost card metadata using a verified successful completion record."""

    details = item.get("details") or {}
    if not (details.get("import_control") or {}).get("realtime_hardlink_enabled"):
        return False
    if (
        (details.get("realtime_hardlink") or {}).get("state") == "linked"
        and (details.get("source_identity") or {}).get("kind") == "realtime_hardlink"
    ):
        return False
    if item.get("state") in {"importing", "imported"}:
        return False
    record = details.get("realtime_hardlink") or {}
    if record.get("state") != "linked":
        history = store.latest_rss_history_for_torrent(
            item.get("downloader_id"), item.get("info_hash")
        ) or {}
        record = (history.get("payload") or {}).get("realtime_hardlink") or {}
    if record.get("state") != "linked":
        return False
    if details.get("multi_version_parent_id"):
        record = {
            **record,
            "content_path": str(item.get("source_path") or ""),
            "files": [
                row for row in record.get("files") or []
                if int(row["file_index"]) == int(details["multi_version_index"])
            ],
        }
    mappings = store.list_file_mappings(
        item.get("downloader_id"), item.get("info_hash"),
        media_id=item.get("id"),
    )
    updated, content, verified = reuse_realtime_hardlinks(mappings, record)
    details = copy.deepcopy(details)
    details["realtime_hardlink"] = verified
    details["source_identity"] = {
        "kind": "realtime_hardlink",
        "source_path": content,
        "qb_source_path": (
            (details.get("source_identity") or {}).get("qb_source_path")
            or item.get("source_path") or ""
        ),
        "deletion_scope": "persisted_file_mappings_only",
    }
    persisted = store.replace_file_mappings(
        item.get("downloader_id"), item.get("info_hash"), updated,
    )
    details["file_mappings"] = persisted
    item.update({"source_path": content, "details": details, "updated_at": utc_now()})
    if item.get("failure_message") == REALTIME_SOURCE_REQUIRED:
        item.update({"failure_code": "", "failure_message": ""})
    store.upsert_media_item(item)
    return True
