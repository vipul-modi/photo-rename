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


class IntRateTqdm(tqdm):
    """tqdm subclass that displays rate as integer with img/s unit and aligned output."""
    
    # ANSI color codes
    CYAN = '\033[96m'
    GREEN = '\033[92m'
    YELLOW = '\033[93m'
    BLUE = '\033[94m'
    RESET = '\033[0m'
    BOLD = '\033[1m'
    
    @staticmethod
    def format_meter(n, total, elapsed, ncols=None, prefix='', ascii=False,
                     unit='it', unit_scale=False, rate=None, bar_format=None,
                     postfix=None, unit_divisor=1000, initial=0, colour=None,
                     **extra_kwargs):
        C = IntRateTqdm
        if rate is None and elapsed:
            rate = (n - initial) / elapsed
        rate_str = f"{int(rate):>6}" if rate else "     ?"
        
        n_str = f"{n:>6}"
        total_str = f"{total:>6}"
        
        # Colorful format: cyan desc, green bar, yellow counts, blue time/rate
        custom_format = (
            f'{C.CYAN}{{desc}}{C.RESET}: {{percentage:3.0f}}%|{C.GREEN}{{bar}}{C.RESET}| '
            f'{C.YELLOW}{n_str}{C.RESET}/{C.YELLOW}{total_str}{C.RESET} '
            f'[{C.BLUE}{{elapsed}}<{{remaining}}{C.RESET}, {C.CYAN}{rate_str} img/s{C.RESET}]'
        )
        
        return tqdm.format_meter(n, total, elapsed, ncols=ncols, prefix=prefix,
                                  ascii=ascii, unit=unit, unit_scale=unit_scale,
                                  rate=rate, bar_format=custom_format, postfix=postfix,
                                  unit_divisor=unit_divisor, initial=initial,
                                  colour=colour, **extra_kwargs)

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


def rename_photos_in_folder(folder: Path, dry_run: bool = False, pbar=None) -> tuple[int, int]:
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
        if pbar:
            pbar.update(1)
    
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
        
        ext = photo_path.suffix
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
    dup_counter_start: int,
    pbar=None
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
        dup_name = f"duplicate_{dup_counter:04d}{dup_file.suffix}"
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
    renamed, no_exif = rename_photos_in_folder(folder, dry_run, pbar)
    
    return renamed, no_exif, len(dups), dup_counter


@click.command()
@click.option('--target', '-t', required=True, type=click.Path(exists=True, file_okay=False),
              help='Directory containing photos to rename.')
@click.option('--duplicates', '-d', required=True, type=click.Path(file_okay=False),
              help='Directory where duplicate photos will be moved.')
@click.option('--dry-run', is_flag=True, help='Preview changes without modifying any files.')
@click.option('--log', '-l', 'log_file', type=click.Path(dir_okay=False), default='photo_rename.log',
              help='Log file path.')
def main(target: str, duplicates: str, dry_run: bool, log_file: str):
    """
    Rename photos by date taken and detect duplicates within folders.

    \b
    NAMING FORMAT:
      Photos are renamed to IMG_yyyy-mm-dd_nnnn.ext
      - yyyy-mm-dd : Date from EXIF or file modification time
      - nnnn       : Counter for same-day photos (0001 = earliest)
      - ext        : Original extension, lowercased

    \b
    DUPLICATE HANDLING:
      Duplicates detected by content hash within each folder.
      Moved to <duplicates>/source/ with kept copy in <duplicates>/kept/

    \b
    SUPPORTED FORMATS:
      .jpg .jpeg .png .heic .heif .tiff .tif .bmp .gif .webp

    \b
    EXAMPLES:
      python photo_rename.py -t ./Photos -d ./Duplicates
      python photo_rename.py -t C:\\Photos -d C:\\Dups --dry-run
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
    
    click.secho("Photo Rename", fg='cyan', bold=True, nl=False)
    click.echo(" - Mode: ", nl=False)
    click.secho(mode, fg='yellow' if dry_run else 'green', bold=True)
    click.echo(f"Log file: {log_path}")
    
    # Find leaf directories
    click.secho("Scanning for photo folders...", fg='blue')
    leaf_dirs = find_leaf_directories(target_path)
    
    # Count total photos across all folders
    all_photos: list[tuple[Path, Path]] = []  # (folder, photo)
    for folder in leaf_dirs:
        for f in folder.iterdir():
            if f.is_file() and f.suffix.lower() in SUPPORTED_EXTENSIONS:
                all_photos.append((folder, f))
    
    click.echo("Found ", nl=False)
    click.secho(str(len(all_photos)), fg='cyan', bold=True, nl=False)
    click.echo(" photo(s) in ", nl=False)
    click.secho(str(len(leaf_dirs)), fg='cyan', bold=True, nl=False)
    click.echo(" folder(s)")
    logger.info(f"Found {len(all_photos)} photos in {len(leaf_dirs)} leaf directories")
    
    if not all_photos:
        click.secho("No photos found.", fg='yellow')
        return
    
    # Create duplicates directories
    if not dry_run:
        (duplicates_path / 'source').mkdir(parents=True, exist_ok=True)
        (duplicates_path / 'kept').mkdir(parents=True, exist_ok=True)
    
    # Process each folder with file-based progress
    total_renamed = 0
    total_no_exif = 0
    total_duplicates = 0
    dup_counter = 1
    
    pbar = IntRateTqdm(total=len(all_photos), desc="Processing")
    
    for folder in leaf_dirs:
        renamed, no_exif, dups, dup_counter = process_folder(folder, duplicates_path, dry_run, dup_counter, pbar)
        total_renamed += renamed
        total_no_exif += no_exif
        total_duplicates += dups
    
    pbar.close()
    
    # Summary
    click.echo()
    if dry_run:
        click.secho("[DRY RUN] ", fg='yellow', bold=True, nl=False)
    click.secho("Done!", fg='green', bold=True)
    click.echo("  Files renamed:    ", nl=False)
    click.secho(str(total_renamed), fg='green' if total_renamed > 0 else 'white', bold=True)
    click.echo("  Duplicates found: ", nl=False)
    click.secho(str(total_duplicates), fg='yellow' if total_duplicates > 0 else 'white', bold=True)
    click.echo("  Files without EXIF: ", nl=False)
    click.secho(str(total_no_exif), fg='yellow' if total_no_exif > 0 else 'white')
    
    logger.info("-" * 60)
    logger.info("SUMMARY")
    logger.info(f"  Files renamed: {total_renamed}")
    logger.info(f"  Duplicates found: {total_duplicates}")
    logger.info(f"  Files without EXIF: {total_no_exif}")
    logger.info("=" * 60)


if __name__ == '__main__':
    main()
