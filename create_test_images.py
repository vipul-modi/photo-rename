#!/usr/bin/env python3
"""Create test images for photo_rename testing."""

from pathlib import Path
from datetime import datetime
from PIL import Image
import piexif
import shutil

TEST_DIR = Path(__file__).parent / "test_photos"

def create_image_with_exif(filepath: Path, color: tuple, date: datetime):
    filepath.parent.mkdir(parents=True, exist_ok=True)
    img = Image.new('RGB', (100, 100), color=color)
    exif_dict = {'Exif': {piexif.ExifIFD.DateTimeOriginal: date.strftime('%Y:%m:%d %H:%M:%S')}}
    exif_bytes = piexif.dump(exif_dict)
    img.save(filepath, exif=exif_bytes)
    print(f"Created: {filepath.relative_to(TEST_DIR)} (date: {date.strftime('%Y-%m-%d %H:%M')})")

def main():
    # Clean and create
    if TEST_DIR.exists():
        shutil.rmtree(TEST_DIR)
    TEST_DIR.mkdir(parents=True)
    
    # Folder 1: vacation photos with duplicates
    folder1 = TEST_DIR / "2024" / "vacation"
    create_image_with_exif(folder1 / "DSC_001.jpg", (255, 0, 0), datetime(2024, 7, 15, 10, 30))
    create_image_with_exif(folder1 / "DSC_002.jpg", (0, 255, 0), datetime(2024, 7, 15, 11, 45))
    create_image_with_exif(folder1 / "DSC_003.jpg", (0, 0, 255), datetime(2024, 7, 15, 14, 20))
    create_image_with_exif(folder1 / "DSC_004.jpg", (255, 255, 0), datetime(2024, 7, 16, 9, 0))
    # Duplicate of DSC_001
    shutil.copy2(folder1 / "DSC_001.jpg", folder1 / "DSC_001_copy.jpg")
    print(f"Created duplicate: 2024/vacation/DSC_001_copy.jpg")
    
    # Folder 2: birthday party
    folder2 = TEST_DIR / "2024" / "birthday"
    create_image_with_exif(folder2 / "IMG_100.jpg", (128, 0, 128), datetime(2024, 3, 20, 18, 0))
    create_image_with_exif(folder2 / "IMG_101.jpg", (0, 128, 128), datetime(2024, 3, 20, 18, 30))
    create_image_with_exif(folder2 / "IMG_102.jpg", (128, 128, 0), datetime(2024, 3, 20, 19, 15))
    # Duplicate of IMG_100
    shutil.copy2(folder2 / "IMG_100.jpg", folder2 / "party_photo.jpg")
    print(f"Created duplicate: 2024/birthday/party_photo.jpg")
    
    # Folder 3: random folder with no duplicates
    folder3 = TEST_DIR / "misc"
    create_image_with_exif(folder3 / "photo1.jpg", (100, 100, 100), datetime(2024, 1, 5, 12, 0))
    create_image_with_exif(folder3 / "photo2.jpg", (150, 150, 150), datetime(2024, 1, 5, 12, 30))
    
    total = len(list(TEST_DIR.rglob("*.jpg")))
    print(f"\nCreated {total} test images in {TEST_DIR}")

if __name__ == '__main__':
    main()
