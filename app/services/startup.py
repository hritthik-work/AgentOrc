"""Bounded startup inventory. Optional dependencies never prevent startup."""
import asyncio
import json
import logging

from app.services.diagnostics import dependencies, probe, http_check

logger = logging.getLogger("uvicorn.error")


async def docker_command(*args):
    process = await asyncio.create_subprocess_exec(
        "docker", *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
    )
    try:
        async with asyncio.timeout(8):
            output, _ = await process.communicate()
    except BaseException:
        if process.returncode is None:
            process.kill()
        await process.wait()
        raise
    if process.returncode:
        raise RuntimeError("Docker command failed")
    return output.decode().strip()


async def docker_inventory():
    output = await docker_command("ps", "-a", "--format", "{{json .}}")
    containers = [json.loads(line) for line in output.splitlines() if line]
    relevant = [item for item in containers if any(name in item["Names"].lower()
                for name in ("litellm", "librechat", "langfuse", "agentorc"))]
    postgres = [item for item in relevant if "postgres" in item["Names"].lower()
                and ("litellm" in item["Names"].lower() or "agentorc" in item["Names"].lower())
                and "langfuse" not in item["Names"].lower() and item.get("State") == "running"]
    async def sql(item):
        # Execute an actual query, rather than inferring DB health from a running container.
        value = await docker_command("exec", item["Names"], "psql", "-U", "litellm",
                                     "-d", "litellm", "-tAc", "SELECT 1")
        if value != "1":
            raise RuntimeError("PostgreSQL query failed")
        return {"container": item["Names"], "query": "SELECT 1", "result": 1}
    checks = {item["Names"]: await probe(lambda item=item: sql(item)) for item in postgres}
    return {"containers": [{"name": item["Names"], "state": item.get("State"),
                            "status": item["Status"]} for item in relevant],
            "litellm_postgres": checks or {"status": "not_found"}}


async def report(state):
    logger.info("AgentOrc mode=%s", state.gateway.settings.mode)
    with state.history.connect() as db:
        counts = {table: db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                  for table in ("users", "threads", "registrations")}
    logger.info("SQLite ready path=%s resources=%s", state.history.path, counts)
    logger.info("Connector catalog resources=%s eligible_agents=%s",
                {key: len(records) for key, records in state.registry.snapshot.items()},
                list(state.orchestrator.eligible(state.registry.snapshot)))
    async def readiness():
        return await http_check(state.gateway.root + "/health/readiness", headers=state.gateway.headers())
    resources, docker, ready = await asyncio.gather(dependencies(state), probe(docker_inventory), probe(readiness))
    resources["litellm_readiness"] = ready
    resources["docker"] = docker
    for name, result in resources.items():
        logger.info("Resource %s: %s", name, json.dumps(result))
    return resources
