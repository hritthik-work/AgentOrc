"""Run from the repository root: python -m app.services.lifecycle up all."""
import argparse
import subprocess
import sys

from app.settings import ROOT

STACKS = ("litellm", "legacy-litellm", "langfuse", "librechat")
GROUPS = {
    "litellm": ["litellm", "litellm-postgres"],
    "librechat": ["librechat", "librechat-mongodb"],
    "langfuse": ["langfuse", "langfuse-worker", "langfuse-postgres", "clickhouse", "redis", "minio"],
}


def main():
    parser = argparse.ArgumentParser(description="AgentOrc local service lifecycle")
    parser.add_argument("action", choices=["up", "restart", "stop", "status", "logs", "serve"])
    parser.add_argument("stack", nargs="?", default="all", choices=["all", *STACKS])
    args = parser.parse_args()
    if args.action == "serve":
        return subprocess.call([sys.executable, "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", "8000"], cwd=ROOT)
    env = ROOT / ".env"
    if not env.is_file():
        parser.error("Run python -m app.services.setup first")
    compose = "infra/litellm/compose.yaml" if args.stack == "legacy-litellm" else "infra/compose.yaml"
    command = ["docker", "compose", "--env-file", str(env), "-f", str(ROOT / compose)]
    command += {"up": ["up", "-d", "--wait", "--wait-timeout", "180"],
                "restart": ["restart"], "stop": ["stop"], "status": ["ps", "-a"], "logs": ["logs", "--tail", "100"]}[args.action]
    if args.stack not in ("all", "legacy-litellm"):
        if args.action == "up":
            command.extend(["langfuse", "langfuse-worker"] if args.stack == "langfuse" else [args.stack])
        else:
            command.extend(GROUPS[args.stack])
    return subprocess.call(command, cwd=ROOT)


if __name__ == "__main__":
    raise SystemExit(main())
