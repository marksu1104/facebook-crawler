"""Create the local environment and launch the app on Windows, macOS, and Linux."""
import hashlib
import shutil
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parent


def prepare_environment(root):
    environment = root / ".venv"
    python = environment / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
    if not python.is_file():
        if environment.exists():
            raise RuntimeError("The .venv folder is incomplete or belongs to another OS. Rename it and try again.")
        print("Setting up Social Watch (first launch)...", flush=True)
        try:
            subprocess.run([sys.executable, "-m", "venv", str(environment)], check=True)
        except BaseException:
            # Remove only the half-made folder from this run, so the next launch starts over.
            shutil.rmtree(environment, ignore_errors=True)
            raise
    requirements = root / "requirements.txt"
    required_hash = hashlib.sha256(requirements.read_bytes()).hexdigest().upper()
    stamp = environment / "requirements.sha256"
    installed_hash = stamp.read_text(encoding="ascii").strip() if stamp.is_file() else ""
    if required_hash != installed_hash:
        print("Installing app dependencies...", flush=True)
        try:
            subprocess.run([str(python), "-m", "pip", "install", "--disable-pip-version-check",
                            "-r", str(requirements)], check=True)
        except subprocess.CalledProcessError:
            if subprocess.run([str(python), "-c", "import pip"], capture_output=True).returncode:
                raise RuntimeError("The .venv folder has no pip. Rename it and try again. "
                                   "On Debian or Ubuntu, first run: sudo apt install python3-venv") from None
            raise
        stamp.write_text(required_hash + "\n", encoding="ascii")
    return python


def run_app(command):
    process = subprocess.Popen(command, cwd=ROOT)
    try:
        return process.wait()
    except KeyboardInterrupt:
        # Ctrl+C reaches the app as well. Give it time to close the tracking browser.
        print("Closing Social Watch. Press Ctrl+C again to force it.", flush=True)
        try:
            process.wait(timeout=45)
        except (KeyboardInterrupt, subprocess.TimeoutExpired):
            process.kill()
            process.wait()
        return 130


def main():
    if sys.version_info < (3, 10):
        print("Python 3.10+ is required. Install a newer Python and try again.", file=sys.stderr)
        return 1
    try:
        python = prepare_environment(ROOT)
        return run_app([str(python), str(ROOT / "verify.py"), *sys.argv[1:]])
    except (OSError, RuntimeError, subprocess.CalledProcessError) as error:
        print(f"Could not start Social Watch: {error}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
