"""Keep site Mandarin evidence separate from an explicit user label choice."""

from typing import Any, Dict, Optional


MANDARIN_MEDIA_CATEGORIES = {"外语电影", "动画电影"}
PENDING_MEDIA_CATEGORIES = {"", "未识别", "未分类"}
EDITION_LABEL_FIELDS = ("extended", "directors_cut", "edition_added")


def mandarin_category_policy(category: object) -> str:
    normalized = str(category or "").strip()
    if normalized in PENDING_MEDIA_CATEGORIES:
        return "pending"
    return "apply" if normalized in MANDARIN_MEDIA_CATEGORIES else "skip"


def merge_label_choices(
    labels: Dict[str, Any], choices: Optional[Dict[str, Any]],
) -> Dict[str, Any]:
    merged = dict(labels)
    if not isinstance(choices, dict):
        return merged
    mandarin = bool(choices.get("mandarin"))
    # Older clients always submit both checkboxes, even when only TMDB changed.
    override = choices.get("mandarin_override")
    if override is None:
        override = (
            bool(labels.get("mandarin_manual_override"))
            or mandarin != bool(labels.get("mandarin"))
        )
    merged.update({
        "source": "manual",
        "manual_override": True,
        "mandarin": mandarin,
        "effects": bool(choices.get("effects")),
        "mandarin_manual_override": bool(override),
    })
    # Older clients omit these fields; omission must preserve newer choices.
    for key in ("extended", "directors_cut"):
        if key in choices:
            merged[key] = bool(choices[key])
    return merged


def task_labels_after_card_edit(labels: Dict[str, Any], previous: Dict[str, Any]) -> Dict[str, Any]:
    """Edition choices belong to a split card, not its shared torrent history."""
    return {
        **{key: value for key, value in labels.items() if key not in EDITION_LABEL_FIELDS},
        **{key: previous[key] for key in EDITION_LABEL_FIELDS if key in previous},
    }


def resolve_mandarin_labels(
    labels: Dict[str, Any], category: object,
) -> tuple[Dict[str, Any], bool, bool]:
    resolved = dict(labels)
    if not any(key in labels for key in (
        "mandarin", "mandarin_applied", "mandarin_pending", "mandarin_manual_override",
    )):
        return resolved, False, False
    policy = mandarin_category_policy(category)
    hit = bool(labels.get("mandarin"))
    explicit = bool(labels.get("mandarin_manual_override"))
    add_cn = hit and (explicit or policy == "apply")
    remove_cn = bool(labels.get("mandarin_applied")) and not add_cn
    resolved.update({
        "media_category": str(category or "").strip(),
        "mandarin_allowed": add_cn,
        "mandarin_pending": hit and not explicit and policy == "pending",
        "mandarin_applied": add_cn,
        "mandarin_skipped": hit and not explicit and policy == "skip",
    })
    resolved.pop("mandarin_skip_reason", None)
    if resolved["mandarin_skipped"]:
        resolved["mandarin_skip_reason"] = f"媒体分类“{category}”不检查国语标签"
    return resolved, add_cn, remove_cn
