#!/usr/bin/env python3
"""Cross-platform launcher for SignalPulse (silent background, console, stop, and Windows shortcuts).

Replaces fragile cmd.exe / PowerShell / VBScript chaining with pure Python stdlib logic.
"""
from __future__ import annotations

import argparse
import ctypes
import importlib.util
import os
import signal
import socket
import subprocess
import sys
import time
import urllib.request
import webbrowser
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
PID_FILE = DATA_DIR / "signalpulse.pid"
LOG_FILE = DATA_DIR / "signalpulse.log"
ERR_FILE = DATA_DIR / "signalpulse.err.log"
REQ_FILE = BASE_DIR / "requirements.txt"

HOST = "127.0.0.1"
PORT = int(os.getenv("PORT", "8080"))
URL = f"http://localhost:{PORT}"
HEALTH_URL = f"http://{HOST}:{PORT}/api/health"

REQUIRED_MODULES = (
    "fastapi",
    "uvicorn",
    "httpx",
    "feedparser",
    "bs4",
    "dotenv",
    "pydantic",
)


def is_windows() -> bool:
    return os.name == "nt"


def show_error(message: str, title: str = "SignalPulse") -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    try:
        with ERR_FILE.open("a", encoding="utf-8") as f:
            f.write(f"\n[launcher] {message}\n")
    except Exception:
        pass
    if is_windows():
        try:
            ctypes.windll.user32.MessageBoxW(0, message, title, 0x10)  # MB_ICONERROR
            return
        except Exception:
            pass
    print(f"[{title}] ERROR: {message}", file=sys.stderr)


def show_info(message: str, title: str = "SignalPulse") -> None:
    print(message)
    if is_windows() and not sys.stdout:
        try:
            ctypes.windll.user32.MessageBoxW(0, message, title, 0x40)  # MB_ICONINFORMATION
        except Exception:
            pass


def port_is_open(host: str = HOST, port: int = PORT, timeout: float = 0.4) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def wait_for_health(timeout_sec: float = 20.0) -> bool:
    deadline = time.monotonic() + timeout_sec
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(HEALTH_URL, timeout=1.5) as resp:
                if resp.status == 200:
                    return True
        except Exception:
            time.sleep(0.35)
    return False


def tail_file(path: Path, max_chars: int = 700) -> str:
    try:
        text = path.read_text(encoding="utf-8", errors="replace").strip()
        return text[-max_chars:] if len(text) > max_chars else text
    except Exception:
        return ""


def get_console_python() -> str:
    """Returns python.exe (not pythonw.exe) for running pip / uvicorn."""
    exe = Path(sys.executable)
    if is_windows() and exe.name.lower() == "pythonw.exe":
        candidate = exe.with_name("python.exe")
        if candidate.exists():
            return str(candidate)
    return str(exe)


def get_windowless_python() -> str:
    """Returns pythonw.exe on Windows if available, else current executable."""
    exe = Path(sys.executable)
    if is_windows() and exe.name.lower() == "python.exe":
        candidate = exe.with_name("pythonw.exe")
        if candidate.exists():
            return str(candidate)
    return str(exe)


def missing_modules() -> list[str]:
    return [m for m in REQUIRED_MODULES if importlib.util.find_spec(m) is None]


def ensure_dependencies(console: bool = False) -> None:
    missing = missing_modules()
    if not missing:
        return
    if console:
        print(f"Installing missing packages ({', '.join(missing)})...")
    py_exe = get_console_python()
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    kwargs: dict = {"cwd": str(BASE_DIR)}
    if is_windows() and not console:
        kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
    with LOG_FILE.open("a", encoding="utf-8") as out, ERR_FILE.open("a", encoding="utf-8") as err:
        proc = subprocess.run(
            [py_exe, "-m", "pip", "install", "--quiet", "-r", str(REQ_FILE)],
            stdout=out,
            stderr=err,
            **kwargs,
        )
    if proc.returncode != 0:
        raise RuntimeError(
            f"Failed to install dependencies (exit {proc.returncode}).\n\n"
            f"{tail_file(ERR_FILE) or 'Check your internet connection.'}"
        )


def start_silent(open_browser: bool = True) -> int:
    if port_is_open():
        if open_browser:
            webbrowser.open(URL)
        return 0

    try:
        ensure_dependencies(console=False)
    except Exception as exc:
        show_error(str(exc))
        return 1

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    py_exe = get_console_python()
    cmd = [
        py_exe,
        "-m",
        "uvicorn",
        "app.main:app",
        "--host",
        HOST,
        "--port",
        str(PORT),
    ]

    creationflags = 0
    start_new_session = False
    if is_windows():
        creationflags = (
            getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
            | getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        )
    else:
        start_new_session = True

    with LOG_FILE.open("a", encoding="utf-8") as out, ERR_FILE.open("w", encoding="utf-8") as err:
        proc = subprocess.Popen(
            cmd,
            cwd=str(BASE_DIR),
            stdin=subprocess.DEVNULL,
            stdout=out,
            stderr=err,
            creationflags=creationflags,
            start_new_session=start_new_session,
            close_fds=not is_windows(),
        )

    PID_FILE.write_text(str(proc.pid), encoding="utf-8")

    if wait_for_health(timeout_sec=20.0):
        if open_browser:
            webbrowser.open(URL)
        return 0

    err_tail = tail_file(ERR_FILE)
    show_error(
        "SignalPulse did not respond on port "
        f"{PORT} within 20 seconds.\n\n"
        f"Log file: {ERR_FILE}\n\n"
        f"{err_tail or '(no error output recorded)'}"
    )
    return 1


def start_console(open_browser: bool = True) -> int:
    if port_is_open():
        print(f"SignalPulse is already running at {URL}")
        if open_browser:
            webbrowser.open(URL)
        return 0

    ensure_dependencies(console=True)
    py_exe = get_console_python()
    print(f"Starting SignalPulse on {URL} (press Ctrl+C to stop)...")
    if open_browser:
        # Open browser in a helper thread once /api/health responds
        import threading

        def _opener() -> None:
            if wait_for_health(timeout_sec=20.0):
                webbrowser.open(URL)

        threading.Thread(target=_opener, daemon=True).start()

    return subprocess.call(
        [py_exe, "-m", "uvicorn", "app.main:app", "--host", HOST, "--port", str(PORT)],
        cwd=str(BASE_DIR),
    )


def stop_server() -> int:
    stopped = False
    if PID_FILE.exists():
        try:
            pid = int(PID_FILE.read_text(encoding="utf-8").strip())
            if is_windows():
                res = subprocess.run(
                    ["taskkill", "/PID", str(pid), "/T", "/F"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                stopped = res.returncode == 0
            else:
                os.kill(pid, signal.SIGTERM)
                stopped = True
        except Exception:
            pass
        try:
            PID_FILE.unlink()
        except Exception:
            pass

    if is_windows() and port_is_open():
        # Fallback: find any listener PID on PORT via netstat
        try:
            out = subprocess.check_output(["netstat", "-ano", "-p", "TCP"], text=True)
            for line in out.splitlines():
                parts = line.split()
                if len(parts) >= 5 and parts[1].endswith(f":{PORT}") and parts[3].upper() == "LISTENING":
                    pid = parts[4]
                    subprocess.run(
                        ["taskkill", "/PID", pid, "/T", "/F"],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                    )
                    stopped = True
        except Exception:
            pass

    print("SignalPulse stopped." if stopped else "SignalPulse is not currently running.")
    return 0


def _vbs_str(value: str) -> str:
    """Quotes a string for VBScript without doubling backslashes."""
    return '"' + value.replace('"', '""') + '"'


def build_shortcut_vbs(pyw: str, launcher_path: str, work_dir: str) -> str:
    lines = [
        'Set ws = CreateObject("WScript.Shell")',
        'For Each folder In Array(ws.SpecialFolders("Desktop"), ws.SpecialFolders("Startup"))',
        '    Set s = ws.CreateShortcut(folder & "\\SignalPulse.lnk")',
        f"    s.TargetPath = {_vbs_str(pyw)}",
        f"    s.Arguments = Chr(34) & {_vbs_str(launcher_path)} & Chr(34)",
        f"    s.WorkingDirectory = {_vbs_str(work_dir)}",
        '    s.Description = "SignalPulse Sentinel Agent (Silent)"',
        "    s.Save",
        "Next",
    ]
    return "\r\n".join(lines) + "\r\n"


def create_windows_shortcuts() -> int:
    if not is_windows():
        print("Shortcut installation is only needed on Windows.")
        return 0

    pyw = get_windowless_python()
    launcher_path = str(BASE_DIR / "launcher.py")
    work_dir = str(BASE_DIR)

    tmp_vbs = Path(os.environ.get("TEMP", str(DATA_DIR))) / "signalpulse_shortcuts.vbs"
    tmp_vbs.parent.mkdir(parents=True, exist_ok=True)
    tmp_vbs.write_text(build_shortcut_vbs(pyw, launcher_path, work_dir), encoding="ascii", errors="replace")
    try:
        res = subprocess.run(["cscript", "//nologo", str(tmp_vbs)], cwd=work_dir)
        if res.returncode != 0:
            show_error("Could not create Desktop and Startup shortcuts.")
            return 1
    finally:
        try:
            tmp_vbs.unlink()
        except Exception:
            pass

    print("Created silent shortcuts:")
    print("  1. Desktop -> SignalPulse (no CMD window)")
    print("  2. Startup -> auto-starts silently when Windows boots")
    print("Starting SignalPulse silently now...")
    return start_silent(open_browser=True)


def main() -> int:
    parser = argparse.ArgumentParser(description="SignalPulse Launcher")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--console", action="store_true", help="Run with visible console output")
    group.add_argument("--stop", action="store_true", help="Stop background SignalPulse server")
    group.add_argument(
        "--install-shortcuts",
        action="store_true",
        help="Create Windows silent Desktop + Startup shortcuts and launch",
    )
    parser.add_argument("--no-browser", action="store_true", help="Do not auto-open the browser")
    args = parser.parse_args()

    if args.stop:
        return stop_server()
    if args.install_shortcuts:
        return create_windows_shortcuts()
    if args.console:
        return start_console(open_browser=not args.no_browser)
    return start_silent(open_browser=not args.no_browser)


if __name__ == "__main__":
    raise SystemExit(main())
