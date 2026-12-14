"""Create a local virtual environment on first launch, then run the game."""

from pathlib import Path
import subprocess
import sys
import venv


def main():
    if sys.version_info < (3, 10):
        print("Нужен Python 3.10 или новее.")
        return 1
    root = Path(__file__).resolve().parent
    environment = root / ".venv"
    python = environment / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
    try:
        if not python.exists():
            print("Первый запуск: создаём окружение игры…", flush=True)
            venv.create(environment, with_pip=True)
        check = subprocess.run([str(python), "-c", "import importlib.metadata as m; assert m.version('pygame-ce') == '2.5.8'; assert m.version('panda3d') == '1.10.16'; assert m.version('panda3d-gltf') == '1.3.0'; assert m.version('panda3d-simplepbr') == '0.13.1'"],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if check.returncode:
            print("Устанавливаем 3D-движок и интерфейс. Первый запуск требует интернета…", flush=True)
            subprocess.run([str(python), "-m", "pip", "install", "--disable-pip-version-check", "-r", str(root / "requirements.txt")], check=True)
        return subprocess.call([str(python), str(root / "main.py"), *sys.argv[1:]], cwd=root)
    except (OSError, subprocess.CalledProcessError) as exc:
        print(f"Не удалось запустить игру: {exc}\nПроверь доступ к интернету и установленный Python.")
        return 1


if __name__ == "__main__":
    sys.exit(main())
