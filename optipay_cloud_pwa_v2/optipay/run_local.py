"""One-command local launcher for OptiPay (works on Windows / macOS / Linux without Docker)."""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("PYTHONPATH", str(ROOT))

if __name__ == "__main__":
    import uvicorn
    print("🚀 Starting OptiPay on http://localhost:8000")
    print("📚 Swagger API Docs:      http://localhost:8000/docs")
    print("👤 Demo account:          demo@optipay.co.il / optipay123")
    uvicorn.run("backend.main:app", host="0.0.0.0", port=8000, reload=True)
