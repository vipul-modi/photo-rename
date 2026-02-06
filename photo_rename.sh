#!/bin/bash
# Photo Rename Tool - Mac/Linux Launcher
# Passes all arguments to photo_rename.py

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
python3 "$SCRIPT_DIR/photo_rename.py" "$@"
