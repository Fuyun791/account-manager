"""后台启动器：用 pythonw 无窗口运行 app.py，输出写入 server.log，PID 写入 server.pid。

由 start.bat 调用；本身也会检查 venv 是否可用。
"""

import subprocess
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent
VENV_PYTHONW = BASE / ".venv" / "Scripts" / "pythonw.exe"
PID_FILE = BASE / "server.pid"
LOG_FILE = BASE / "server.log"


def main():
    if not VENV_PYTHONW.exists():
        print("ERROR: venv pythonw not found. Run: python -m venv .venv")
        sys.exit(1)

    # 若已有实例在运行则跳过
    if PID_FILE.exists():
        old_pid = PID_FILE.read_text(encoding="utf-8").strip()
        if old_pid.isdigit():
            try:
                out = subprocess.run(
                    ["tasklist", "/FI", f"PID eq {old_pid}"],
                    capture_output=True, text=True, timeout=5,
                ).stdout
                if old_pid in out and "python" in out.lower():
                    print(f"Already running with PID {old_pid}")
                    return
            except Exception:
                pass

    log = open(LOG_FILE, "a", encoding="utf-8")
    log.write(f"\n=== launched at {__import__('datetime').datetime.now():%Y-%m-%d %H:%M:%S} ===\n")
    log.flush()
    proc = subprocess.Popen(
        [str(VENV_PYTHONW), str(BASE / "app.py")],
        cwd=str(BASE),
        stdout=log, stderr=subprocess.STDOUT,
        creationflags=subprocess.CREATE_NEW_PROCESS_GROUP,
    )
    PID_FILE.write_text(str(proc.pid), encoding="utf-8")
    print(f"Started account manager in background, PID={proc.pid}")
    print(f"Open http://127.0.0.1:8777  |  log: server.log")


if __name__ == "__main__":
    main()
