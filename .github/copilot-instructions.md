# Copilot Instructions for photo-rename

## Quick Reference

```bash
# Install dependencies
pip install -r requirements.txt

# Run the tool
python photo_rename.py --target <photos_dir> --duplicates <dups_dir>

# Preview without changes
python photo_rename.py -t <photos_dir> -d <dups_dir> --dry-run

# Generate test images
pip install piexif
python create_test_images.py
```

## Architecture

Single-file CLI tool (`photo_rename.py`) using Click for argument parsing:

1. **Scan** - Find leaf directories (no subdirectories) with photos
2. **Dedupe** - Detect duplicates within each folder using size pre-filter + SHA256 hash
3. **Rename** - Rename photos to `IMG_yyyy-mm-dd_nnnn` format sorted by EXIF time

Key functions:
- `find_leaf_directories()` - Recursively find folders with photos
- `detect_duplicates()` - Size pre-filter + hash comparison within folder
- `rename_photos_in_folder()` - Sort by time, rename with counter
- `get_exif_datetime()` - Extract date from EXIF (exifread, then PIL fallback)

## Naming Convention

Output format: `IMG_yyyy-mm-dd_nnnn.ext`
- `yyyy-mm-dd` - Date photo was taken (EXIF DateTimeOriginal or file mtime)
- `nnnn` - 4-digit counter for photos on same day, sorted by time (0001 = earliest)
- `ext` - Original extension, lowercased

## Duplicate Handling

- Duplicates detected by content hash within same folder only
- Duplicate folder structure for human verification:
  - `duplicates/source/` - The duplicate file that was removed
  - `duplicates/kept/` - Copy of the file that was kept (for side-by-side comparison)
- Sequential naming: `duplicate_0001.jpg`, `duplicate_0002.jpg`, etc.

## Conventions

- Use `pathlib.Path` for all file operations
- Logging goes to file only; console uses `click.echo()` and `tqdm`
- EXIF extraction: try exifread first, fallback to PIL for HEIC support
- Two-pass rename to avoid filename conflicts (temp names first)
- Size pre-filter before hashing (files with unique sizes can't be duplicates)

## CLI Options

| Option | Short | Required | Description |
|--------|-------|----------|-------------|
| `--target` | `-t` | Yes | Target directory containing photos |
| `--duplicates` | `-d` | Yes | Directory for duplicate photos |
| `--dry-run` | | No | Preview changes without modifying |
| `--log` | `-l` | No | Log file path (default: photo_rename.log) |

## Supported Extensions

`.jpg`, `.jpeg`, `.png`, `.heic`, `.heif`, `.tiff`, `.tif`, `.bmp`, `.gif`, `.webp`

## Related Project

This tool was created alongside `photo-organizer` which organizes photos into date-based folder structures. photo-rename is simpler - it only renames files in place and dedupes within folders.
