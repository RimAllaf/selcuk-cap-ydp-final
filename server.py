"""Uygulama giriş noktası: python server.py"""

import sys
from pathlib import Path

ROOT = str(Path(__file__).resolve().parent)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from app.server import run

if __name__ == "__main__":
    run()
