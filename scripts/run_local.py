"""
Start all Trade One microservices + Streamlit frontend locally with one command.
Usage:
    python scripts/run_local.py
Press Ctrl+C to cleanly stop every service.
"""
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PYTHON = sys.executable

SERVICES = [
    ("auth-service", [PYTHON, "-m", "uvicorn", "services.auth_service.main:app", "--host", "127.0.0.1", "--port", "8001"]),
    ("market-data-service", [PYTHON, "-m", "uvicorn", "services.market_data_service.main:app", "--host", "127.0.0.1", "--port", "8002"]),
    ("engine-service", [PYTHON, "-m", "uvicorn", "services.engine_service.main:app", "--host", "127.0.0.1", "--port", "8003"]),
    ("broker-service", [PYTHON, "-m", "uvicorn", "services.broker_service.main:app", "--host", "127.0.0.1", "--port", "8004"]),
    ("ledger-service", [PYTHON, "-m", "uvicorn", "services.ledger_service.main:app", "--host", "127.0.0.1", "--port", "8005"]),
    ("ai-assistant-service", [PYTHON, "-m", "uvicorn", "services.ai_assistant.main:app", "--host", "127.0.0.1", "--port", "8006"]),
    ("api-gateway", [PYTHON, "-m", "uvicorn", "gateway.main:app", "--host", "127.0.0.1", "--port", "8000"]),
    ("streamlit-ui", [PYTHON, "-m", "streamlit", "run", str(ROOT / "frontend" / "app.py"), "--server.port", "8501"]),
]


def main():
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")

    procs = []
    print("=" * 72)
    print("Starting Trade One Microservices (Application Layer)")
    print("=" * 72)
    try:
        for name, cmd in SERVICES:
            print(f"  -> Launching {name}...")
            proc = subprocess.Popen(cmd, cwd=str(ROOT), env=env)
            procs.append((name, proc))
            time.sleep(0.5)

        print("\nAll services launched!")
        print("  Frontend (Streamlit):  http://127.0.0.1:8501")
        print("  API Gateway Docs:      http://127.0.0.1:8000/docs")
        print("  Gateway Metrics:       http://127.0.0.1:8000/metrics")
        print("  Health Check:          http://127.0.0.1:8000/health")
        print("\nPress Ctrl+C to stop all services.\n")

        while True:
            time.sleep(1)
            for name, proc in procs:
                if proc.poll() is not None:
                    print(f"[WARN] {name} exited with code {proc.returncode}")
                    return
    except KeyboardInterrupt:
        print("\nShutting down all Trade One services...")
    finally:
        for name, proc in reversed(procs):
            if proc.poll() is None:
                proc.terminate()
        for _, proc in procs:
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
        print("All services stopped cleanly.")


if __name__ == "__main__":
    main()
