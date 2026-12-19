"""BusinessNewsApp Startup Script.

Initializes the SQLite database, starts the FastAPI backend server,
and opens the web UI in the default browser.
"""

from pathlib import Path
import subprocess
import sys
import time
import urllib.request
import webbrowser

BASE_DIR = Path(__file__).resolve().parent
BACKEND_DIR = BASE_DIR / "backend"
DATA_DIR = BASE_DIR / "data"

sys.path.insert(0, str(BACKEND_DIR))

from config import get_section  # noqa: E402
from database import init_app_db  # noqa: E402


def ensure_data_dir() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)


def start_backend() -> subprocess.Popen:
    """Initialize the database and start the FastAPI backend server."""
    app_cfg = get_section("app")
    host = str(app_cfg.get("host", "0.0.0.0"))
    port = int(app_cfg.get("port", 8000))
    local_host = "127.0.0.1" if host in ("0.0.0.0", "::", "") else host
    health_url = f"http://{local_host}:{port}/health"

    print("=" * 60)
    print("BusinessNewsApp - Starting Backend")
    print("=" * 60)

    print("[1/3] Initializing database...")
    init_app_db()
    print("   Database ready.")

    print(f"[2/3] Starting FastAPI server on http://{host}:{port}...")
    server_proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "main:app", "--host", host, "--port", str(port)],
        cwd=str(BACKEND_DIR),
    )

    print("[3/3] Waiting for server to be ready...")
    for _ in range(30):
        try:
            with urllib.request.urlopen(health_url, timeout=2):
                print("   Server is ready!")
                break
        except Exception:
            time.sleep(1)
    else:
        print("   Warning: Server may not be ready yet.")

    return server_proc


def main() -> None:
    ensure_data_dir()
    app_cfg = get_section("app")
    port = int(app_cfg.get("port", 8000))
    app_url = f"http://localhost:{port}/app"

    server_proc = None
    try:
        server_proc = start_backend()
        print(f"\nOpening frontend: {app_url}")
        webbrowser.open(app_url)

        print("\n" + "=" * 60)
        print("BusinessNewsApp is running!")
        print(f"Frontend UI: {app_url}")
        print(f"Backend API: http://localhost:{port}")
        print(f"API Docs:    http://localhost:{port}/docs")
        print("=" * 60)
        print("\nPress Ctrl+C to stop the server.")

        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            print("\nShutting down...")
    finally:
        if server_proc:
            server_proc.terminate()
            server_proc.wait()
            print("Server stopped.")


if __name__ == "__main__":
    main()
