"""
Offline Conclave Demo Runner (`python -m app.demo` / `make demo`).
Runs strictly from cached snapshot & replay CSVs with zero outbound network calls,
no SMTP requirement, simulated SMS only, and an on-screen fixed demo OTP.
"""

import os
import uvicorn
from tempfile import TemporaryDirectory
from pathlib import Path
from dotenv import load_dotenv


def main() -> None:
    load_dotenv()
    if os.getenv("ENVIRONMENT", "").strip().lower() == "production" or os.getenv("RENDER", "").strip().lower() == "true":
        raise RuntimeError("Offline demo disabled in production")
    os.environ["PYTHON_DOTENV_DISABLED"] = "1"
    os.environ["JALSANKET_ISOLATED_DEMO"] = "1"
    os.environ["JALSANKET_DEMO_MODE"] = "true"
    os.environ["ADMIN_WHITELIST_EMAILS"] = "admin@jalsanket.local"
    os.environ["SUPERADMIN_WHITELIST_EMAILS"] = "superadmin@jalsanket.local"
    os.environ["DEMO_STATIC_OTP"] = "123456"
    os.environ["TWILIO_ENABLED"] = "false"
    os.environ["MSG91_ENABLED"] = "false"
    os.environ["ALERT_PROVIDER"] = "mock"
    os.environ.pop("SMTP_HOST", None)

    host = "127.0.0.1"
    port = int(os.getenv("DEMO_PORT", "8000"))
    print(f"\n  JalSanket Offline Demo Mode ready at http://{host}:{port}/demo")
    print("  Demo Operator Emails: superadmin@jalsanket.local (or admin@jalsanket.local)")
    print(f"  Fixed Demo OTP (shown on screen in demo mode only): {os.environ['DEMO_STATIC_OTP']}\n")
    with TemporaryDirectory(prefix="jalsanket-demo-") as folder:
        os.environ["JALSANKET_DB_PATH"] = str(Path(folder) / "demo.db")
        uvicorn.run("app.main:app", host=host, port=port, reload=False)


if __name__ == "__main__":
    main()
