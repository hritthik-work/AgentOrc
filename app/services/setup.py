"""Idempotent local setup: generate only missing credentials, never rotate them."""
import argparse
import os
import secrets
from pathlib import Path

from dotenv import dotenv_values, set_key

from app.settings import ROOT


def initialize(root: Path):
    env = root / ".env"
    if not env.exists():
        env.touch(mode=0o600)
    values = dotenv_values(env)
    defaults = {
        "AGENTORC_USERNAME": "admin", "AGENTORC_PASSWORD": secrets.token_hex(24),
        "CHAINLIT_AUTH_SECRET": secrets.token_hex(32), "AGENTORC_MODE": "mock",
        "AGENTORC_DB": "db/history.sqlite3",
        "LITELLM_BASE_URL": "http://127.0.0.1:4000/v1",
        "LITELLM_API_KEY": "sk-" + secrets.token_hex(32),
        "LITELLM_DB_PASSWORD": secrets.token_hex(24),
        "LITELLM_ROUTING_MODEL": values.get("LITELLM_MODEL") or "phi4-mini",
        "LITELLM_SYNTHESIS_MODEL": "phi4-mini",
        "LANGFUSE_BASE_URL": "http://127.0.0.1:3000",
        "LANGFUSE_PUBLIC_KEY": "pk-lf-" + secrets.token_hex(16),
        "LANGFUSE_SECRET_KEY": "sk-lf-" + secrets.token_hex(32),
        "LANGFUSE_DB_PASSWORD": secrets.token_hex(24),
        "LANGFUSE_NEXTAUTH_SECRET": secrets.token_hex(32),
        "LANGFUSE_SALT": secrets.token_hex(32),
        "LANGFUSE_ENCRYPTION_KEY": secrets.token_hex(32),
        "LANGFUSE_INIT_USER_EMAIL": "admin@agentorc.local",
        "LANGFUSE_INIT_USER_PASSWORD": secrets.token_hex(24),
        "CLICKHOUSE_PASSWORD": secrets.token_hex(24), "REDIS_AUTH": secrets.token_hex(24),
        "MINIO_ROOT_PASSWORD": secrets.token_hex(24),
        "LIBRECHAT_JWT_SECRET": secrets.token_hex(32),
        "LIBRECHAT_JWT_REFRESH_SECRET": secrets.token_hex(32),
        "LIBRECHAT_CREDS_KEY": secrets.token_hex(32), "LIBRECHAT_CREDS_IV": secrets.token_hex(16),
    }
    changed = []
    for name, value in defaults.items():
        # Upgrade only the known legacy default; preserve custom database paths.
        if not values.get(name) or (name == "AGENTORC_DB" and values[name] == ".agentorc/history.sqlite3"):
            set_key(str(env), name, value, quote_mode="always")
            changed.append(name)
    if os.name != "nt":
        env.chmod(0o600)
    (root / "db").mkdir(exist_ok=True)
    return changed


def main():
    argparse.ArgumentParser(description=__doc__).parse_args()
    changed = initialize(ROOT)
    print("Local setup ready. Updated setting names: " + (", ".join(changed) or "none"))
    print("Credentials are stored in .env. Existing credentials and custom paths are preserved.")
    print("Next: python -m app.services.lifecycle up all")


if __name__ == "__main__":
    main()
