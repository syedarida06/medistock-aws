import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent


def _load_dotenv_file(env_path: Path) -> None:
    """Load key=value pairs from .env if python-dotenv is unavailable or not yet loaded."""
    if not env_path.exists():
        return
    try:
        from dotenv import load_dotenv

        load_dotenv(env_path)
        return
    except ImportError:
        pass

    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        os.environ.setdefault(key, value)


_load_dotenv_file(BASE_DIR / ".env")


class Config:
    """Application configuration loaded from environment variables."""

    SECRET_KEY = os.environ.get("SECRET_KEY", "medistock-dev-secret-change-in-production")
    STORAGE_MODE = os.environ.get("STORAGE_MODE", "local").strip().lower()
    AWS_REGION = os.environ.get("AWS_REGION", "us-east-1").strip()

    DYNAMODB_USERS_TABLE = os.environ.get("DYNAMODB_USERS_TABLE", "MediStock_Users").strip()
    DYNAMODB_MEDICINES_TABLE = os.environ.get("DYNAMODB_MEDICINES_TABLE", "MediStock_Medicines").strip()
    DYNAMODB_ALERTS_TABLE = os.environ.get("DYNAMODB_ALERTS_TABLE", "MediStock_Alerts").strip()

    SNS_TOPIC_ARN = os.environ.get("SNS_TOPIC_ARN", "").strip()
    EXPIRY_WARNING_DAYS = int(os.environ.get("EXPIRY_WARNING_DAYS", "30"))
    LOCAL_DATA_DIR = os.environ.get("LOCAL_DATA_DIR", str(BASE_DIR / "data"))
