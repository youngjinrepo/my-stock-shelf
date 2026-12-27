"""Application configuration loaded from backend/.env."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

BACKEND_ROOT = Path(__file__).resolve().parent.parent
ENV_PATH = BACKEND_ROOT / ".env"
load_dotenv(ENV_PATH)


@dataclass(frozen=True)
class Settings:
    dart_api_key: str
    ecos_api_key: str
    fred_api_key: str
    sec_user_agent: str
    data_dir: Path
    db_path: Path


def get_settings() -> Settings:
    """Reload .env and return current settings."""
    load_dotenv(ENV_PATH, override=True)
    data_dir = BACKEND_ROOT / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    return Settings(
        dart_api_key=os.getenv("DART_API_KEY", "").strip(),
        ecos_api_key=os.getenv("ECOS_API_KEY", "").strip(),
        fred_api_key=os.getenv("FRED_API_KEY", "").strip(),
        sec_user_agent=os.getenv(
            "SEC_USER_AGENT", "my-stock-shelf/0.1 (contact@example.com)"
        ).strip(),
        data_dir=data_dir,
        db_path=data_dir / "stock_shelf.db",
    )
