"""
BusinessNewsApp Startup Script
Run this to start the backend server and serve the frontend.
"""

import sys
import os
import subprocess
import webbrowser
import time
from pathlib import Path

BASE_DIR = Path(__file__).parent.absolute()
BACKEND_DIR = BASE_DIR / "backend"
FRONTEND_DIR = BASE_DIR / "frontend"
DATA_DIR = BASE_DIR / "data"

def ensure_data_dir():
    DATA_DIR.mkdir(parents=True, exist_ok=True)

def start_backend():
    """Start the FastAPI backend server."""
    print("=" * 60)
    print("BusinessNewsApp - Starting Backend")
    print("=" * 60)
    
    # Initialize database
    print("[1/3] Initializing database...")
    sys.path.insert(0, str(BACKEND_DIR))
    from database import init_db, seed_categories_and_industries
    init_db()
    seed_categories_and_industries()
    print("   Database ready.")
    
    # Start uvicorn server
    print("[2/3] Starting FastAPI server on http://0.0.0.0:8000...")
    server_proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"],
        cwd=str(BACKEND_DIR),
    )
    
    # Wait for server to be ready
    print("[3/3] Waiting for server to be ready...")
    import urllib.request
    for i in range(30):
        try:
            urllib.request.urlopen("http://0.0.0.0:8000/", timeout=2)
            print("   Server is ready!")
            break
        except:
            time.sleep(1)
    else:
        print("   Warning: Server may not be ready yet.")
    
    return server_proc

def main():
    ensure_data_dir()
    
    server_proc = None
    try:
        server_proc = start_backend()
        
        # Open frontend in browser
        frontend_path = FRONTEND_DIR / "index.html"
        print(f"\nOpening frontend: {frontend_path}")
        webbrowser.open("http://localhost:8000/app")
        
        print("\n" + "=" * 60)
        print("BusinessNewsApp is running!")
        print("Backend API: http://0.0.0.0:8000")
        print("Frontend: Open frontend/index.html in your browser")
        print("API Docs: http://0.0.0.0:8000/docs")
        print("=" * 60)
        print("\nPress Ctrl+C to stop the server.")
        
        # Keep running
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