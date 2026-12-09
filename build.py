"""Build all MomodoraStandalone artifacts from the repository root."""
from pathlib import Path
import subprocess
import sys


def main():
    project = Path(__file__).resolve().parent
    memory_build = project / "memory-helper" / "build_artifacts.py"
    package_build = project / "python-client" / "build_apworld.py"

    subprocess.run([sys.executable, str(memory_build)], check=True)
    subprocess.run([sys.executable, str(package_build), "--skip-memory-build", *sys.argv[1:]], check=True)


if __name__ == "__main__":
    main()