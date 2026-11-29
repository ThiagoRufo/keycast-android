"""Script automatizado de build: PyInstaller (--onedir) + Inno Setup -> KeyCast-Setup.exe."""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src import APP_VERSION  # noqa: E402
from src.binaries import ensure_binaries  # noqa: E402

ISCC_CANDIDATES = [
    Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Inno Setup 6" / "ISCC.exe",
    Path(r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe"),
    Path(r"C:\Program Files\Inno Setup 6\ISCC.exe"),
]


def find_iscc() -> Path:
    from_path = shutil.which("ISCC") or shutil.which("iscc")
    if from_path:
        return Path(from_path)
    for candidate in ISCC_CANDIDATES:
        if candidate.is_file():
            return candidate
    raise FileNotFoundError(
        "Inno Setup 6 (ISCC.exe) não encontrado. Instale via: winget install --id JRSoftware.InnoSetup"
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Compila KeyCast.exe e gera o instalador Windows.")
    parser.add_argument(
        "--export-dir",
        type=Path,
        default=None,
        help="Pasta externa opcional para copiar o KeyCast-Setup.exe final.",
    )
    parser.add_argument(
        "--clean-after",
        action="store_true",
        help="Remove build/ e dist/ do repositório após exportar o instalador.",
    )
    args = parser.parse_args()

    print(f"=== Build KeyCast v{APP_VERSION} ===")

    # 1. Garante ícone e binários oficiais (ADB + scrcpy)
    icon_path = ROOT / "assets" / "keycast.ico"
    if not icon_path.is_file():
        subprocess.run(
            [sys.executable, str(ROOT / "packaging" / "make_icon.py")],
            check=True,
            cwd=str(ROOT),
        )
    ensure_binaries(print)

    # 2. Compila com PyInstaller (--onedir)
    print("[1/3] Compilando KeyCast.exe via PyInstaller...")
    subprocess.run(
        [
            sys.executable,
            "-m",
            "PyInstaller",
            "--noconfirm",
            "--clean",
            str(ROOT / "packaging" / "keycast.spec"),
        ],
        check=True,
        cwd=str(ROOT),
    )

    # 3. Copia bin/, docs/Manual_KeyCast.pdf e assets/keycast.ico ao lado do KeyCast.exe
    dist_app = ROOT / "dist" / "KeyCast"
    if not (dist_app / "KeyCast.exe").is_file():
        raise RuntimeError("PyInstaller não gerou dist/KeyCast/KeyCast.exe")

    print("[2/3] Empacotando binários USB (ADB + scrcpy), manual PDF e ícone...")
    shutil.copytree(ROOT / "bin", dist_app / "bin", dirs_exist_ok=True)
    (dist_app / "docs").mkdir(exist_ok=True)
    shutil.copy2(ROOT / "docs" / "Manual_KeyCast.pdf", dist_app / "docs" / "Manual_KeyCast.pdf")
    (dist_app / "assets").mkdir(exist_ok=True)
    shutil.copy2(icon_path, dist_app / "assets" / "keycast.ico")

    # 4. Compila o instalador com Inno Setup 6
    iscc = find_iscc()
    print(f"[3/3] Gerando instalador via Inno Setup ({iscc})...")
    subprocess.run(
        [
            str(iscc),
            f"/DMyAppVersion={APP_VERSION}",
            "packaging\\installer.iss",
        ],
        check=True,
        cwd=str(ROOT),
    )

    installer_name = f"KeyCast-Setup-v{APP_VERSION}.exe"
    built_installer = ROOT / "dist" / "installer" / installer_name
    if not built_installer.is_file():
        raise RuntimeError(f"Instalador esperado não encontrado: {built_installer}")

    size_mb = built_installer.stat().st_size / (1024 * 1024)
    print(f"[OK] Instalador gerado: {built_installer} ({size_mb:.2f} MB)")

    if args.export_dir is not None:
        args.export_dir.mkdir(parents=True, exist_ok=True)
        dest = args.export_dir / installer_name
        shutil.copy2(built_installer, dest)
        print(f"[OK] Instalador exportado para: {dest}")

    if args.clean_after:
        for folder in (ROOT / "build", ROOT / "dist"):
            if folder.exists():
                shutil.rmtree(folder, ignore_errors=True)
        print("[OK] Pastas temporárias build/ e dist/ removidas do projeto.")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
