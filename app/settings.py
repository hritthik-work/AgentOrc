import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv
from pydantic import TypeAdapter

ROOT = Path(__file__).resolve().parents[1]
Mode = Literal["mock", "live"]


@dataclass(frozen=True)
class Settings:
    root: Path
    database: Path
    mode: Mode
    gateway: str
    routing_model: str
    synthesis_model: str
    api_key: str = field(repr=False)
    management_key: str = field(repr=False)

    @classmethod
    def load(cls):
        load_dotenv(ROOT / ".env")
        routing_model = os.getenv("LITELLM_ROUTING_MODEL") or os.getenv("LITELLM_MODEL", "")
        return cls(
            root=ROOT,
            database=ROOT / os.getenv("AGENTORC_DB", "db/history.sqlite3"),
            mode=TypeAdapter(Mode).validate_python(os.getenv("AGENTORC_MODE", "mock")),
            gateway=os.getenv("LITELLM_BASE_URL", "http://127.0.0.1:4000/v1").rstrip("/"),
            routing_model=routing_model,
            synthesis_model=os.getenv("LITELLM_SYNTHESIS_MODEL") or routing_model,
            api_key=os.getenv("LITELLM_VIRTUAL_KEY") or os.getenv("LITELLM_API_KEY", ""),
            management_key=os.getenv("LITELLM_MANAGEMENT_KEY", ""),
        )
