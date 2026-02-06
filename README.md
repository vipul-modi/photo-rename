# photo-rename

Rename photos by date taken and detect duplicates within folders.

## Features

- Recursively scans target folder for leaf directories with photos
- Detects duplicates within each folder (using size + hash)
- Moves duplicates to a comparison folder (`duplicates/source/` and `duplicates/kept/`)
- Renames photos to `IMG_yyyy-mm-dd_nnnn` format
- Sorts by time taken (lower number = earlier time)
- Progress bar and detailed logging

## Installation

```bash
pip install -r requirements.txt
```

## Usage

```bash
# Preview changes (dry run)
python photo_rename.py --target /path/to/photos --duplicates /path/to/duplicates --dry-run

# Rename photos
python photo_rename.py --target /path/to/photos --duplicates /path/to/duplicates

# Custom log file
python photo_rename.py -t /photos -d /duplicates -l custom.log
```

## Options

| Option | Short | Description |
|--------|-------|-------------|
| `--target` | `-t` | Target directory containing photos (required) |
| `--duplicates` | `-d` | Directory for duplicate photos (required) |
| `--dry-run` | | Preview changes without modifying files |
| `--log` | `-l` | Log file path (default: photo_rename.log) |

## Output

Photos are renamed to: `IMG_yyyy-mm-dd_nnnn.ext`

- `yyyy-mm-dd` - Date photo was taken (from EXIF or file date)
- `nnnn` - Counter for photos on the same day, sorted by time

Duplicates are moved to:
- `duplicates/source/` - The duplicate file
- `duplicates/kept/` - Copy of the kept file (for comparison)

## Supported Formats

JPG, JPEG, PNG, HEIC, HEIF, TIFF, TIF, BMP, GIF, WEBP
