#!/usr/bin/env python3
"""Setup script for downloading sherpa-onnx model files.

Downloads ne/model.int8.onnx, hi/model.int8.onnx, and tokens.txt from
Hugging Face repo: parismitaglobalsolutions/indicconformer-sherpa-onnx

If automatic download fails (e.g., no HF token, network restrictions),
the script will indicate the expected file locations and provide
manual download instructions.
"""

import os
import sys
from pathlib import Path

REPO_ID = "parismitaglobalsolutions/indicconformer-sherpa-onnx"
MODELS_DIR = Path(__file__).resolve().parent / "models"

# Expected file paths after download
EXPECTED_FILES = [
    MODELS_DIR / "ne" / "model.int8.onnx",
    MODELS_DIR / "hi" / "model.int8.onnx",
    MODELS_DIR / "tokens.txt",
]


def check_files():
    """Check which expected files exist."""
    status = {}
    for f in EXPECTED_FILES:
        if f.exists():
            size = os.path.getsize(f)
            status[str(f)] = f"OK ({size} bytes)"
        else:
            status[str(f)] = "MISSING"
    return status


def download_with_hf_hub():
    """Attempt to download files using huggingface_hub.

    Returns True if all files were downloaded successfully.
    """
    try:
        from huggingface_hub import hf_hub_download
    except ImportError:
        print("huggingface_hub not installed. Run: pip install huggingface_hub")
        return False

    MODELS_DIR.mkdir(parents=True, exist_ok=True)

    # Ensure subdirectories exist
    (MODELS_DIR / "ne").mkdir(parents=True, exist_ok=True)
    (MODELS_DIR / "hi").mkdir(parents=True, exist_ok=True)

    all_ok = True
    for filename in ["ne/model.int8.onnx", "hi/model.int8.onnx", "tokens.txt"]:
        local_path = MODELS_DIR / filename
        if local_path.exists():
            # Already exists, just verify
            size = os.path.getsize(local_path)
            print(f"  [OK] {filename} already exists ({size} bytes)")
            continue

        print(f"Downloading {filename}...", end=" ")
        try:
            # Download directly to the models directory
            downloaded_path = hf_hub_download(
                repo_id=REPO_ID,
                filename=filename,
                cache_dir=str(MODELS_DIR),
            )
            # After download, the file might be at the exact path or in a substructure
            if downloaded_path and os.path.exists(downloaded_path):
                # Move/copy to expected location if needed
                target = MODELS_DIR / filename
                if not target.exists():
                    shutil.copy2(downloaded_path, str(target))
                    size = os.path.getsize(target)
                    print(f"OK ({size} bytes)")
                else:
                    size = os.path.getsize(target)
                    print(f"OK ({size} bytes)")
            else:
                # Check if it ended up somewhere else in Models dir
                found = False
                for root, dirs, files in os.walk(MODELS_DIR):
                    if filename in files:
                        fpath = Path(root) / filename
                        shutil.copy2(str(fpath), str(target))
                        size = os.path.getsize(target)
                        print(f"OK ({size} bytes)")
                        found = True
                        break
                if not found:
                    print("(downloaded but path unknown)")
                    all_ok = False
        except Exception as e:
            print(f"FAILED: {e}")
            all_ok = False

    return all_ok


def main():
    print(f"Sherpa-onnx IndicConformer models setup")
    print(f"Repo: {REPO_ID}")
    print(f"Target directory: {MODELS_DIR}/")
    print()

    # Check existing files
    existing = check_files()
    found_any = any(v.startswith("OK") for v in existing.values())

    if found_any:
        print("Existing files found:")
        for path, status in existing.items():
            print(f"  {status}  {path}")
        print()

    # Try to download missing files
    if not all(v.startswith("OK") for v in existing.values()):
        print("Attempting to download missing files...")
        success = download_with_hf_hub()
    else:
        success = True

    # Final check
    existing = check_files()
    all_found = all(v.startswith("OK") for v in existing.values())

    print()
    if all_found:
        print("All required model files are present in ./models/")
        print("\nExpected structure:")
        print("  ./models/ne/model.int8.onnx  (Nepali recognizer model)")
        print("  ./models/hi/model.int8.onnx  (Hindi recognizer model)")
        print("  ./models/tokens.txt           (Shared tokenizer)")
    else:
        missing = [k for k, v in existing.items() if not v.startswith("OK")]
        print(f"Some files are still missing: {missing}")
        print("\nManual download required:")
        print(f"  1. Go to: https://huggingface.co/{REPO_ID}/tree/main")
        print("  2. Download these files manually:")
        print("     - ne/model.int8.onnx")
        print("     - hi/model.int8.onnx")
        print("     - tokens.txt")
        print("  3. Place them in ./models/ne/, ./models/hi/, and ./models/ respectively")
        print("  4. Ensure the directory structure matches the expected paths above")
        success = False

    if not success:
        sys.exit(1)


if __name__ == "__main__":
    main()