import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

DATA = Path(__file__).parent / "data"


@dataclass(frozen=True)
class Settings:
    mock_mode: bool = True
    database: Path = Path(".nutrition/app.db")

    @classmethod
    def from_env(cls) -> "Settings":
        load_dotenv()
        if os.getenv("ENABLE_REAL_ORDERS", "false").lower() != "false":
            raise ValueError("Real ordering is unavailable")
        mode = os.getenv("MOCK_MODE", "true").lower()
        if mode not in {"true", "false"}:
            raise ValueError("MOCK_MODE must be true or false")
        return cls(mode == "true", Path(os.getenv("NUTRITION_DB", ".nutrition/app.db")))
