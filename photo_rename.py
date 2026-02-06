#!/usr/bin/env python3
"""Photo Rename - Rename photos by date taken and detect duplicates within folders."""

import hashlib
import logging
import os
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from typing import Optional

import click
import exifread
from PIL import Image
from tqdm import tqdm

# Suppress library warnings
logging.getLogger('PIL').setLevel(logging.ERROR)
logging.getLogger('exifread').setLevel(logging.ERROR)

SUPPORTED_EXTENSIONS = {'.jpg', '.jpeg', '.png', '.heic', '.heif', '.tiff', '.tif', '.bmp', '.gif', '.webp'}

logger = logging.getLogger(__name__)


def setup_logging(log_path: Path):
    """Configure logging to file."""
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s | %(levelname)-7s | %(message)s',
        handlers=[logging.FileHandler(log_path, encoding='utf-8')]
    )


def get_file_hash(filepath: Path, chunk_size: int = 65536) -> str:
    """Calculate SHA256 hash of file content."""
    sha256 = hashlib.sha256()
    with open(filepath, 'rb') as f:
        while chunk := f.read(chunk_size):
            sha256.update(chunk)
    return sha256.hexdigest()


def get_exif_datetime(filepath: Path) -> Optional[datetime]:
    """Extract datetime from EXIF metadata."""
    try:
        with open(filepath, 'rb') as f:
            tags = exifread.process_file(f, stop_tag='EXIF DateTimeOriginal', details=False)
        
        date_tag = tags.get('EXIF DateTimeOriginal') or tags.get('Image DateTime')
        if date_tag:
            return datetime.strptime(str(date_tag), '%Y:%m:%d %H:%M:%S')
    except Exception:
        pass
    
    # Fallback: try PIL for HEIC support
    try:
        with Image.open(filepath) as img:
            exif = img._getexif()
            if exif and 36867 in exif:  # DateTimeOriginal
                return datetime.strptime(exif[36867], '%Y:%m:%d %H:%M:%S')
    except Exception:
        pass
    
    return None


def get_file_datetime(filepath: Path) -> datetime:
    """Get datetime for file - EXIF or file modification time."""
    exif_dt = get_exif_datetime(filepath)
    if exif_dt:
        return exif_dt
    return datetime.fromtimestamp(filepath.stat().st_mtime)


def find_leaf_directories(target: Path) -> list[Path]:
    """Find all leaf directories (directories with no subdirectories)."""
    leaf_dirs = []
    for dirpath, dirnames, filenames in os.walk(target):
        if not dirnames:  # No subdirectories = leaf directory
            path = Path(dirpath)
            # Check if it has any photo files
            photos = [f for f in path.iterdir() if f.is_file() and f.suffix.lower() in SUPPORTED_EXTENSIONS]
            if photos:
                leaf_dirs.append(path)
    return leaf_dirs


def detect_duplicates(folder: Path) -> list[tuple[Path, Path]]:
    """
    Detect duplicates within a folder using size pre-filter and hash.
    Returns list of (duplicate, kept) pairs.
    """
    photos = [f for f in folder.iterdir() if f.is_file() and f.suffix.lower() in SUPPORTED_EXTENSIONS]
    if len(photos) < 2:
        return []
    
    # Group by size first (quick pre-filter)
    size_groups: dict[int, list[Path]] = {}
    for p in photos:
        try:
            size = p.stat().st_size
            size_groups.setdefault(size, []).append(p)
        except OSError:
            continue
    
    # Only hash files that share a size
    files_to_hash = []
    for files in size_groups.values():
        if len(files) > 1:
            files_to_hash.extend(files)
    
    if not files_to_hash:
        return []
    
    # Hash and detect duplicates
    hash_map: dict[str, Path] = {}
    duplicates: list[tuple[Path, Path]] = []
    
    for filepath in files_to_hash:
        try:
            file_hash = get_file_hash(filepath)
            if file_hash in hash_map:
                duplicates.append((filepath, hash_map[file_hash]))
            else:
                hash_map[file_hash] = filepath
        except Exception as e:
            logger.error(f"Failed to hash {filepath}: {e}")
    
    return duplicates


def rename_photos_in_folder(folder: Path, dry_run: bool = False) -> tuple[int, int]:
    """
    Rename photos in folder to IMG_yyyy-mm-dd_nnnn format.
    Returns (renamed_count, no_exif_count).
    """
    photos = [f for f in folder.iterdir() if f.is_file() and f.suffix.lower() in SUPPORTED_EXTENSIONS]
    if not photos:
        return 0, 0
    
    # Get datetime for each photo and sort by time
    photo_times: list[tuple[Path, datetime, bool]] = []  # (path, datetime, has_exif)
    for p in photos:
        exif_dt = get_exif_datetime(p)
        if exif_dt:
            photo_times.append((p, exif_dt, True))
        else:
            photo_times.append((p, datetime.fromtimestamp(p.stat().st_mtime), False))
    
    # Sort by datetime (earliest first)
    photo_times.sort(key=lambda x: x[1])
    
    # Group by date for counter
    date_counters: dict[str, int] = {}
    renames: list[tuple[Path, Path]] = []
    no_exif_count = 0
    
    for photo_path, dt, has_exif in photo_times:
        if not has_exif:
            no_exif_count += 1
            logger.warning(f"NO EXIF: {photo_path.name} - using file date")
        
        date_str = dt.strftime('%Y-%m-%d')
        counter = date_counters.get(date_str, 0) + 1
        date_counters[date_str] = counter
        
        ext = photo_path.suffix.lower()
        new_name = f"IMG_{date_str}_{counter:04d}{ext}"
        new_path = folder / new_name
        
        if photo_path != new_path:
            renames.append((photo_path, new_path))
            logger.info(f"RENAME: {photo_path.name} -> {new_name}")
    
    if not dry_run and renames:
        # Two-pass rename to avoid conflicts
        temp_renames = []
        for old_path, new_path in renames:
            temp_path = folder / f"_temp_{old_path.name}"
            old_path.rename(temp_path)
            temp_renames.append((temp_path, new_path))
        
        for temp_path, new_path in temp_renames:
            temp_path.rename(new_path)
    
    return len(renames), no_exif_count


def process_folder(
    folder: Path,
    duplicates_dir: Path,
    dry_run: bool,
    dup_counter_start: int
) -> tuple[int, int, int, int]:
    """
    Process a single leaf folder: detect duplicates and rename.
    Returns (renamed_count, no_exif_count, duplicates_count, next_dup_counter).
    """
    # Detect duplicates first
    dups = detect_duplicates(folder)
    dup_counter = dup_counter_start
    
    # Move duplicates before renaming
    for dup_file, kept_file in dups:
        dup_name = f"duplicate_{dup_counter:04d}{dup_file.suffix.lower()}"
        dup_source = duplicates_dir / 'source' / dup_name
        dup_kept = duplicates_dir / 'kept' / dup_name
        
        logger.info(f"DUPLICATE: {dup_file.name} matches {kept_file.name}")
        logger.info(f"  -> Moving to: {dup_source}")
        
        if not dry_run:
            try:
                shutil.move(str(dup_file), str(dup_source))
                shutil.copy2(str(kept_file), str(dup_kept))
            except Exception as e:
                logger.error(f"Failed to handle duplicate {dup_file}: {e}")
        
        dup_counter += 1
    
    # Rename remaining photos
    renamed, no_exif = rename_photos_in_folder(folder, dry_run)
    
    return renamed, no_exif, len(dups), dup_counter


@click.command()
@click.option('--target', '-t', required=True, type=click.Path(exists=True, file_okay=False),
              help='Target directory containing photos to rename')
@click.option('--duplicates', '-d', required=True, type=click.Path(file_okay=False),
              help='Directory for duplicate photos')
@click.option('--dry-run', is_flag=True, help='Preview changes without modifying files')
@click.option('--log', '-l', 'log_file', type=click.Path(dir_okay=False), default='photo_rename.log',
              help='Log file path (default: photo_rename.log)')
def main(target: str, duplicates: str, dry_run: bool, log_file: str):
    """Rename photos by date taken and detect duplicates within folders.
    
    Photos are renamed to IMG_yyyy-mm-dd_nnnn format, sorted by time taken.
    Duplicates within each folder are moved to a separate directory for review.
    """
    target_path = Path(target).resolve()
    duplicates_path = Path(duplicates).resolve()
    log_path = Path(log_file).resolve()
    
    setup_logging(log_path)
    
    mode = 'DRY RUN' if dry_run else 'RENAME'
    
    logger.info("=" * 60)
    logger.info("Photo Rename Started")
    logger.info("=" * 60)
    logger.info(f"Target: {target_path}")
    logger.info(f"Duplicates: {duplicates_path}")
    logger.info(f"Mode: {mode}")
    logger.info("-" * 60)
    
    click.echo(f"Photo Rename - Mode: {mode}")
    click.echo(f"Log file: {log_path}")
    
    # Find leaf directories
    click.echo("Scanning for photo folders...")
    leaf_dirs = find_leaf_directories(target_path)
    click.echo(f"Found {len(leaf_dirs)} folder(s) with photos")
    logger.info(f"Found {len(leaf_dirs)} leaf directories with photos")
    
    if not leaf_dirs:
        click.echo("No photos found.")
        return
    
    # Create duplicates directories
    if not dry_run:
        (duplicates_path / 'source').mkdir(parents=True, exist_ok=True)
        (duplicates_path / 'kept').mkdir(parents=True, exist_ok=True)
    
    # Process each folder
    total_renamed = 0
    total_no_exif = 0
    total_duplicates = 0
    dup_counter = 1
    
    for folder in tqdm(leaf_dirs, desc="Processing"):
        renamed, no_exif, dups, dup_counter = process_folder(folder, duplicates_path, dry_run, dup_counter)
        total_renamed += renamed
        total_no_exif += no_exif
        total_duplicates += dups
    
    # Summary
    click.echo()
    click.echo(f"{'[DRY RUN] ' if dry_run else ''}Done!")
    click.echo(f"  Files renamed: {total_renamed}")
    click.echo(f"  Duplicates found: {total_duplicates}")
    click.echo(f"  Files without EXIF: {total_no_exif}")
    
    logger.info("-" * 60)
    logger.info("SUMMARY")
    logger.info(f"  Files renamed: {total_renamed}")
    logger.info(f"  Duplicates found: {total_duplicates}")
    logger.info(f"  Files without EXIF: {total_no_exif}")
    logger.info("=" * 60)


if __name__ == '__main__':
    main()
