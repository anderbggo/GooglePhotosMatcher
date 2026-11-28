"""Multi-part Google Takeout consolidation and album unification engine."""

import hashlib
import os
from pathlib import Path
import shutil
import re

from matching import normalized_name, sidecar_media_name

# Takeout parts are named "Takeout", "Takeout 2", "Takeout (1)", "Takeout Part 01",
# "takeout-20240101T000000Z-001", etc. Other folders only count when they contain
# a Google Photos export, so albums such as "Party" or "Takeout sushi" are never parts.
_PART_NUMBER = r"(?:[\s_-]*(?:part[\s_-]*)?\(?\d+\)?)?"
TAKEOUT_DIR_PATTERNS = (
    re.compile(rf"(?:google[\s_-]*)?takeout{_PART_NUMBER}", re.IGNORECASE),
    re.compile(r"takeout-\d{8}t\d{6}z(?:-\d+)?", re.IGNORECASE),
)

GOOGLE_PHOTOS_SUBDIRS = (
    "Google Photos",
    "Fotos de Google Fotos",
    "Google Fotos",
)
DEFAULT_DEST_NAME = "Takeout_Consolidated"


def is_takeout_partition(directory: Path) -> bool:
    """Return True if directory represents a Google Takeout partition."""
    if not directory.is_dir():
        return False
    if (directory / ".gpm_consolidated").exists():
        return False
    name = directory.name.lower()
    if name.endswith(("_consolidated", "_merged")):
        return False
    for pattern in TAKEOUT_DIR_PATTERNS:
        if pattern.fullmatch(name):
            return True
    for sub in GOOGLE_PHOTOS_SUBDIRS:
        if (directory / sub).is_dir() or (directory / "Takeout" / sub).is_dir():
            return True
    return False


def find_takeout_partitions(root_folder: Path) -> list[Path]:
    """Find all sibling Takeout partition directories under root_folder."""
    root = Path(root_folder).resolve()
    if not root.is_dir():
        return []

    partitions = []
    try:
        entries = sorted(root.iterdir(), key=lambda p: p.name.casefold())
    except OSError:
        return []

    for entry in entries:
        if entry.is_dir() and not entry.name.startswith((".", "MatchedMedia", "EditedRaw")):
            if is_takeout_partition(entry):
                partitions.append(entry)

    return partitions


def detect_multipart_takeout(folder: Path) -> tuple[Path, list[Path]]:
    """Detect if folder contains multiple Takeout partitions, or is itself a partition in a multi-part set.

    Returns (root_parent, partitions_list).
    """
    root = Path(folder).resolve()
    if not root.is_dir():
        return root, []

    # Check 1: root directory directly contains multiple partitions
    direct = find_takeout_partitions(root)
    if len(direct) > 1:
        return root, direct

    # Check 2: root directory is itself one of several sibling partitions under its parent
    parent = root.parent
    if parent.is_dir() and parent != root:
        siblings = find_takeout_partitions(parent)
        if len(siblings) > 1 and any(s.resolve() == root for s in siblings):
            return parent, siblings

    return root, []


def get_partition_base(partition: Path) -> Path:
    """Resolve the effective media root inside a Takeout partition."""
    for sub in GOOGLE_PHOTOS_SUBDIRS:
        direct = partition / sub
        if direct.is_dir():
            return direct
        nested = partition / "Takeout" / sub
        if nested.is_dir():
            return nested
    if (partition / "Takeout").is_dir():
        return partition / "Takeout"
    return partition


def _file_quick_hash(path: Path) -> tuple[int, bytes]:
    """Return file size and a 4KB sample hash for quick collision deduplication."""
    try:
        stat = path.stat()
        size = stat.st_size
        with path.open("rb") as f:
            sample = f.read(4096)
        return size, hashlib.md5(sample).digest()
    except OSError:
        return -1, b""


def _get_unique_target_path(target: Path) -> Path:
    """Generate a numbered filename if target already exists with different content."""
    if not target.exists():
        return target

    directory = target.parent
    stem = target.stem
    suffix = target.suffix

    # Special handling for .json sidecars with compound extensions e.g. .jpg.json
    if suffix.lower() == ".json":
        inner_path = Path(stem)
        if inner_path.suffix.lower() in (".jpg", ".jpeg", ".png", ".heic", ".mp4", ".mov", ".gif", ".dng"):
            base_stem = inner_path.stem
            media_suffix = inner_path.suffix
            counter = 1
            while True:
                candidate = directory / f"{base_stem}({counter}){media_suffix}.json"
                if not candidate.exists():
                    return candidate
                counter += 1

    counter = 1
    while True:
        candidate = directory / f"{stem}({counter}){suffix}"
        if not candidate.exists():
            return candidate
        counter += 1


def safe_dest_name(name) -> str:
    """Return a single folder name, never a path that escapes the Takeout root."""
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", str(name or "")).strip().strip(".")
    return name or DEFAULT_DEST_NAME


def _renamed_sidecar(json_name: str, media_name: str, new_media_name: str) -> str:
    """Rename a sidecar so it follows its renamed media, keeping suffixes such as .supplemental-metadata."""
    if normalized_name(json_name).startswith(normalized_name(media_name)):
        return new_media_name + json_name[len(media_name):]
    return f"{new_media_name}.json"


def consolidate_takeout_partitions(root_folder: Path, window=None, cancel_event=None, dest_folder_name=DEFAULT_DEST_NAME) -> Path:
    """Consolidate multiple Takeout partitions into a single unified directory structure.

    Combines split albums (e.g. 'Photos from 2020' split across Part 01 and Part 02),
    keeps media files with their matching JSON sidecars, and never overwrites a file.
    Identical duplicates are left in their original part. Returns the consolidated
    folder, or the original root when there is nothing to merge.
    """
    root = Path(root_folder).resolve()
    partitions = find_takeout_partitions(root)

    if len(partitions) <= 1:
        return root

    def log(message):
        if window is not None:
            try:
                window.write_event_value("-LOG-", message)
            except Exception:
                pass

    dest_dir = root / safe_dest_name(dest_folder_name)
    dest_dir.mkdir(exist_ok=True)
    try:
        (dest_dir / ".gpm_consolidated").touch(exist_ok=True)
    except OSError:
        pass

    log(f"Takeout consolidation started: merging {len(partitions)} parts into {dest_dir.name}")

    total_moved = 0
    total_skipped_dup = 0
    total_failed = 0

    for part_idx, part in enumerate(partitions, start=1):
        if cancel_event is not None and cancel_event.is_set():
            log("Takeout consolidation cancelled")
            return dest_dir

        base = get_partition_base(part)
        log(f"Scanning partition {part_idx}/{len(partitions)}: {part.name}")
        # (source folder, normalized media name) -> new media name, for media renamed after a collision
        rename_map = {}

        try:
            # Media first, so sidecars can follow a renamed media file.
            all_files = sorted(base.rglob("*"), key=lambda p: (p.suffix.lower() == ".json", str(p).casefold()))
        except OSError:
            continue

        for source_file in all_files:
            if cancel_event is not None and cancel_event.is_set():
                break
            if source_file.is_symlink() or not source_file.is_file():
                continue

            try:
                rel_path = source_file.relative_to(base)
            except ValueError:
                rel_path = Path(source_file.name)

            dest_file = dest_dir / rel_path
            dest_file.parent.mkdir(parents=True, exist_ok=True)
            is_json = source_file.suffix.lower() == ".json"

            if is_json:
                media_name = sidecar_media_name(source_file.name)[0]
                new_media_name = rename_map.get((source_file.parent, normalized_name(media_name)))
                if new_media_name:
                    dest_file = dest_file.with_name(_renamed_sidecar(source_file.name, media_name, new_media_name))

            if dest_file.exists():
                src_size, src_sample = _file_quick_hash(source_file)
                dst_size, dst_sample = _file_quick_hash(dest_file)
                if src_size == dst_size and src_sample == dst_sample and src_size > 0:
                    # Identical file already consolidated from an earlier partition
                    total_skipped_dup += 1
                    continue
                new_dest_file = _get_unique_target_path(dest_file)
                if not is_json:
                    rename_map[(source_file.parent, normalized_name(source_file.name))] = new_dest_file.name
                dest_file = new_dest_file

            try:
                shutil.move(str(source_file), str(dest_file))
                total_moved += 1
            except OSError as error:
                total_failed += 1
                log(f"ERROR: Could not move {source_file.name} during consolidation: {error}")

    log(f"Takeout consolidation complete: {total_moved} files consolidated, {total_skipped_dup} identical duplicates left in their original part, {total_failed} failed")
    return dest_dir