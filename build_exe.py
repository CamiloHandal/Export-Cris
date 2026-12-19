import subprocess
import sys
from pathlib import Path

import playwright


def main() -> None:
    project_dir = Path(__file__).resolve().parent
    pw_dir = Path(playwright.__file__).resolve().parent
    driver_dir = pw_dir / "driver"

    if not driver_dir.exists():
        raise RuntimeError(f"Driver do Playwright não encontrado em: {driver_dir}")

    ui_dir = project_dir / "offline_ui"
    if not ui_dir.exists():
        raise RuntimeError(f"Pasta offline_ui não encontrada em: {ui_dir}")

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onefile",
        "--windowed",
        "--name",
        "Export-Cris",
        "--add-data",
        f"{driver_dir};playwright/driver",
        "--add-data",
        f"{ui_dir};offline_ui",
        "--hidden-import",
        "playwright.sync_api",
        str(project_dir / "main.py"),
    ]

    print("Executando PyInstaller...")
    print(" ".join(cmd))
    subprocess.run(cmd, cwd=str(project_dir), check=True)
    print("\nBuild concluído! Executável gerado em:")
    print(project_dir / "dist" / "Export-Cris.exe")


if __name__ == "__main__":
    main()
