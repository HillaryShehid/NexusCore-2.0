"""Local runner organizer: file new files into folders the owner picks."""

from __future__ import annotations

import re
import shutil
from pathlib import Path
from typing import Any

MAX_RULES = 30
MAX_EXTENSIONS = 20
MAX_KEYWORDS = 20


def _clean_ext(value: Any) -> str:
    text = str(value or "").strip().lower()
    if not text:
        return ""
    if not text.startswith("."):
        text = "." + text
    return text[:12] if re.fullmatch(r"\.[a-z0-9*_-]{1,10}", text) else ""


def _clean_list(values: Any, *, extensions: bool) -> list[str]:
    if isinstance(values, str):
        values = re.split(r"[,\n;]+", values)
    result: list[str] = []
    for item in values or []:
        cleaned = _clean_ext(item) if extensions else " ".join(str(item or "").lower().split())[:60]
        if cleaned and cleaned not in result:
            result.append(cleaned)
    return result[: MAX_EXTENSIONS if extensions else MAX_KEYWORDS]


def normalize_organizer_config(value: Any) -> dict[str, Any]:
    data = value if isinstance(value, dict) else {}
    source = " ".join(str(data.get("source_folder") or "").split())[:500]
    fallback = " ".join(str(data.get("fallback_destination") or "").split())[:500]
    rules: list[dict[str, Any]] = []
    for item in data.get("rules") or []:
        if not isinstance(item, dict):
            continue
        destination = " ".join(str(item.get("destination") or "").split())[:500]
        if not destination:
            continue
        name = " ".join(str(item.get("name") or "").split())[:80] or destination.rsplit("/", 1)[-1]
        extensions = _clean_list(item.get("extensions"), extensions=True)
        keywords = _clean_list(item.get("keywords"), extensions=False)
        if not extensions and not keywords:
            continue
        rules.append(
            {"name": name, "destination": destination, "extensions": extensions, "keywords": keywords}
        )
    return {
        "source_folder": source,
        "fallback_destination": fallback,
        "rules": rules[:MAX_RULES],
    }


def _unique_target(destination: Path, filename: str) -> Path:
    target = destination / filename
    if not target.exists():
        return target
    stem = Path(filename).stem
    suffix = Path(filename).suffix
    for index in range(2, 1000):
        candidate = destination / f"{stem} ({index}){suffix}"
        if not candidate.exists():
            return candidate
    raise RuntimeError("Could not find a free file name in the destination folder.")


def apply_organizer_rules(
    config: dict[str, Any],
    *,
    dry_run: bool = False,
    source_folder: str | None = None,
) -> dict[str, Any]:
    """Move files from the source folder into the destination picked by each rule.

    Real moves only (unless dry_run). Never deletes a file. Skips folders,
    hidden files, unmatched files and a file already in its target folder.
    """
    clean = normalize_organizer_config(config)
    source_text = " ".join(str(source_folder or clean["source_folder"] or "").split())
    source = Path(source_text).expanduser() if source_text else None
    result: dict[str, Any] = {
        "source_folder": str(source) if source else "",
        "dry_run": bool(dry_run),
        "moved": [],
        "skipped": [],
        "errors": [],
        "moved_count": 0,
        "skipped_count": 0,
        "changed": False,
    }
    if source is None or not source_text:
        result["errors"].append("No source folder is set in the organizer rules.")
        return result
    if not source.exists() or not source.is_dir():
        result["errors"].append(f"Source folder does not exist on this machine: {source}")
        return result
    rules = clean["rules"]
    if not rules and not clean["fallback_destination"]:
        result["errors"].append("No organizer rules or fallback folder are set.")
        return result
    try:
        entries = sorted(source.iterdir(), key=lambda path: path.name.lower())
    except OSError as exc:
        result["errors"].append(f"Could not read the source folder: {exc}")
        return result
    moved_any = False
    for entry in entries:
        if entry.name.startswith("."):
            continue
        if not entry.is_file():
            continue
        lower = entry.name.lower()
        suffix = entry.suffix.lower()
        chosen: dict[str, Any] | None = None
        for rule in rules:
            extensions = rule["extensions"]
            keywords = rule["keywords"]
            if extensions and suffix not in extensions:
                continue
            if keywords and not any(keyword in lower for keyword in keywords):
                continue
            chosen = rule
            break
        if chosen is None and clean["fallback_destination"]:
            chosen = {"name": "Fallback", "destination": clean["fallback_destination"]}
        if chosen is None:
            result["skipped"].append({"file": entry.name, "reason": "No rule matched."})
            continue
        destination_text = str(chosen["destination"])
        destination = Path(destination_text).expanduser()
        if not destination.is_absolute():
            destination = source / destination
        try:
            if destination.resolve() == source.resolve():
                result["skipped"].append({"file": entry.name, "reason": "Already in the target folder."})
                continue
            target = _unique_target(destination, entry.name)
            if not dry_run:
                destination.mkdir(parents=True, exist_ok=True)
                shutil.move(str(entry), str(target))
            moved_any = True
            result["moved"].append(
                {
                    "file": entry.name,
                    "from": str(entry),
                    "to": str(target),
                    "rule": str(chosen.get("name") or ""),
                }
            )
        except Exception as exc:  # noqa: BLE001 - one bad file must not stop the run
            result["errors"].append(f"{entry.name}: {exc}")
    result["moved_count"] = len(result["moved"])
    result["skipped_count"] = len(result["skipped"])
    result["changed"] = bool(moved_any and not dry_run)
    return result


__all__ = ["apply_organizer_rules", "normalize_organizer_config"]
