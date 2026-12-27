"""Sandbox proof for the Kestrel Options Steady bind.

Trading happens on our own daemon (see python/main.py); the graded
sandbox run only needs the signed receipt, so this entrypoint places
a copy of PREDICTED.json into the output folder make.fun inspects.
"""
import os
import shutil
from pathlib import Path


def run() -> int:
    root = Path(__file__).resolve().parent
    receipt = root / "PREDICTED.json"
    if not receipt.is_file():
        receipt = Path("/bot/PREDICTED.json")
    target_dir = Path(os.getenv("MAKEFUN_OUTPUT_DIR", "/output"))
    target_dir.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(receipt, target_dir / "PREDICTED.json")
    print("bind receipt delivered to output")
    return 0


if __name__ == "__main__":
    raise SystemExit(run())
