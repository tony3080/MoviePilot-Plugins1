"""Read-only card projections; persisted records remain complete for all actions."""

import re
from pathlib import PurePosixPath
from typing import Any, Dict


def filename_year(value: Any) -> str:
    name = PurePosixPath(str(value or "").replace("\\", "/")).name
    matches = list(re.finditer(r"(?<![A-Za-z0-9])((?:18|19|20)\d{2})(?![A-Za-z0-9])", name))
    years = {match.group(1) for match in matches}
    # A numeric title alone (for example "1917.1080p.mkv") is not a release year.
    if len(years) != 1 or not any(char.isalpha() for char in name[:matches[-1].start()]):
        return ""
    return next(iter(years))


def year_check(item: Dict[str, Any]) -> Dict[str, Any]:
    """Compare saved source names with recognition; never read or change media."""
    details = item.get("details") or {}
    media = details.get("media") or {}
    media_type = str(item.get("media_type") or "").lower()
    season = item.get("season")
    expected = ""
    if item.get("state") != "unidentified" and item.get("recognition_state") != "unidentified":
        if media_type in {"movie", "电影"}:
            expected = str(media.get("year") or item.get("media_year") or "")
        elif media_type in {"tv", "series", "电视剧", "剧集"} and season is not None:
            years = media.get("season_years") or {}
            if isinstance(years, dict):
                expected = str(years.get(str(season), years.get(season)) or "")
    if not re.fullmatch(r"(?:18|19|20)\d{2}", expected):
        expected = ""
    files = (details.get("inventory_plan") or {}).get("expected_files") or details.get("source_files") or []
    names = [
        (file.get("source_name") or file.get("name") or file.get("current_source_path") or file.get("path") or "")
        if isinstance(file, dict) else str(file)
        for file in files
    ] or [item.get("source_name") or item.get("name") or ""]
    source_years = [filename_year(name) for name in names]
    matched = sum(bool(expected and year == expected) for year in source_years)
    mismatched = sum(bool(expected and year and year != expected) for year in source_years)
    return {
        "state": "mismatch" if mismatched else (
            "match" if matched == len(source_years) else "unknown"
        ),
        "expected_year": expected,
        "source_years": sorted({year for year in source_years if year}),
        "season": season if media_type in {"tv", "series", "电视剧", "剧集"} else None,
        "total": len(source_years), "matched": matched, "mismatched": mismatched,
        "unknown": len(source_years) - matched - mismatched,
    }


def _fields(value: Any, names: tuple) -> Dict[str, Any]:
    if not isinstance(value, dict):
        return {}
    return {name: value[name] for name in names if name in value}


def episode_check(item: Dict[str, Any]) -> Dict[str, Any]:
    """Compare card file count with the recognized season; no disk or network IO."""
    details = item.get("details") or {}
    media = details.get("media") or {}
    plan = details.get("inventory_plan") or {}
    local_count = None
    for files in (plan.get("expected_files"), details.get("source_files"), details.get("file_mappings")):
        if isinstance(files, list):
            local_count = len(files)
            break
    season = item.get("season")
    tmdb_count = None
    is_tv = str(item.get("media_type") or "").lower() in {"tv", "series", "电视剧", "剧集"}
    identified = item.get("state") != "unidentified" and item.get("recognition_state") != "unidentified"
    if is_tv and identified and season is not None:
        for entry in media.get("season_info") or []:
            if not isinstance(entry, dict) or str(entry.get("season_number")) != str(season):
                continue
            value = entry.get("episode_count")
            if not isinstance(value, bool) and re.fullmatch(r"[0-9]+", str(value or "")):
                tmdb_count = int(value) or None
            break
    comparable = tmdb_count is not None and local_count is not None and local_count > 0
    return {
        "state": ("match" if local_count == tmdb_count else "mismatch") if comparable else "unknown",
        "local_count": local_count,
        "tmdb_count": tmdb_count,
        "season": season if is_tv else None,
    }


def compact_card(item: Dict[str, Any]) -> Dict[str, Any]:
    details = item.get("details") or {}
    plan = details.get("inventory_plan") or {}
    path_plan = details.get("path_plan") or {}
    tokens = []
    customizations = []
    for file in plan.get("expected_files") or []:
        recognition = file.get("recognition") or {}
        for token in recognition.get("resource_tokens") or []:
            if token and token not in tokens:
                tokens.append(token)
        customization = recognition.get("customization")
        if customization and customization not in customizations:
            customizations.append(customization)

    compact = _fields(details, (
        "automatic_category", "comment_url", "source_url", "version_count", "media_analysis", "sha1_status",
    ))
    for key, names in {
        "media": ("poster_path", "poster"),
        "manual_override": ("media_type", "tmdb_id", "season", "category"),
        "site_labels": ("status", "reason", "mandarin", "effects", "mandarin_manual_override", "extended", "directors_cut"),
        "manual_labels": ("status", "reason", "mandarin", "effects", "mandarin_manual_override", "extended", "directors_cut"),
        "import_control": ("import_enabled", "task_id"),
        "rss_source": ("detail_url_masked",),
        "torrent": ("size",),
        "inventory": (
            "folder_status", "total_files", "total", "exists_count", "exists",
            "missing_count", "refreshed_at", "refresh_mode",
        ),
    }.items():
        if key in details:
            compact[key] = _fields(details[key], names) if isinstance(details[key], dict) else details[key]
    folder = (details.get("inventory") or {}).get("folder")
    if isinstance(folder, dict):
        compact.setdefault("inventory", {})["folder"] = _fields(folder, ("status",))

    inventory_files = path_plan.get("inventory_files") or []
    return {
        **item,
        "year_check": item.get("year_check") or year_check(item),
        "episode_check": item.get("episode_check") or episode_check(item),
        "details": compact,
        "card_summary": {
            "resource_tokens": tokens,
            "customizations": customizations,
            "expected_directory": plan.get("expected_directory") or "",
            "media_category": path_plan.get("category") or "",
            "target_name": (inventory_files[0].get("path") if inventory_files else "") or "",
        },
    }
