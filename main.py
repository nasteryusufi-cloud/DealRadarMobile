import sys
from pathlib import Path

# src klasorunu path'e ekle
src_path = Path(__file__).parent / "src"
if str(src_path) not in sys.path:
    sys.path.insert(0, str(src_path))

import flet as ft
from ui.app import run_mobile_app

def main() -> None:
    ft.run(run_mobile_app)

if __name__ == "__main__":
    main()
