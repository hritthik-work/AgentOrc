import json
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Annotated, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, HttpUrl, StringConstraints, model_validator

RecordID = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9_-]{0,63}$")]
EnvName = Annotated[str, StringConstraints(pattern=r"^AGENTORC_UPSTREAM_[A-Z0-9_]+$")]
Collection = Literal["agents", "models", "mcp_servers", "rest_servers"]


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    id: RecordID
    name: str = Field(min_length=1)


class Connection(Record):
    enabled: bool = False
    registration: Literal["existing", "managed"] = "existing"
    alias: str = Field(min_length=1)
    url: HttpUrl | None = None
    credential_env: EnvName | None = None


class ModelConnection(Connection):
    upstream_model: str | None = None

    @model_validator(mode="after")
    def check_upstream(self):
        if self.registration == "managed" and not (self.url and self.upstream_model):
            raise ValueError("Managed models require url and upstream_model")
        return self


class MCPConnection(Connection):
    alias: RecordID
    auth_type: Literal["none", "bearer_token", "api_key"] = "none"

    @model_validator(mode="after")
    def check_upstream(self):
        if self.registration == "managed" and not self.url:
            raise ValueError("Managed MCP servers require url")
        if self.registration == "managed" and self.auth_type != "none" and not self.credential_env:
            raise ValueError("Authenticated MCP servers need a credential environment variable")
        return self


class RestConnection(Record):
    url: HttpUrl
    method: Literal["GET", "POST"] = "POST"
    credential_env: EnvName | None = None
    enabled: Literal[False] = False


class AgentRecord(Record):
    protocol: Literal["chat_completions", "mcp", "responses", "rest"]
    enabled: bool = False
    description: str = Field(min_length=1)
    capabilities: tuple[str, ...] = ()
    connection: RecordID | None = None
    tool: str | None = None
    mock_reply: str | None = None
    mock_sources: tuple[HttpUrl, ...] = ()


SCHEMAS = {
    "agents": AgentRecord, "models": ModelConnection,
    "mcp_servers": MCPConnection, "rest_servers": RestConnection,
}


def write_atomic(path: Path, contents: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as handle:
        temp = Path(handle.name)
        try:
            handle.write(contents)
            handle.flush()
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)


class ConnectorCatalog:
    def __init__(self, root: Path):
        self.root = root
        self.agent_file = root / "connectors" / "agents" / "catalog.yaml"
        self.directories = {
            "models": root / "connectors" / "models", "mcp_servers": root / "connectors" / "mcp_servers",
            "rest_servers": root / "connectors" / "rest_servers",
        }
        self.snapshot = self.load()

    def load(self) -> dict:
        raw = yaml.safe_load(self.agent_file.read_text(encoding="utf-8")) or {}
        records = {"agents": raw["agents"]}
        for collection, directory in self.directories.items():
            records[collection] = []
            for path in sorted(directory.glob("*.json")):
                item = json.loads(path.read_text(encoding="utf-8"))
                if item.get("id") != path.stem:
                    raise ValueError(f"Record ID must match filename: {path.name}")
                records[collection].append(item)
        snapshot = {}
        for collection, items in records.items():
            entries = [SCHEMAS[collection].model_validate(item) for item in items]
            snapshot[collection] = {entry.id: entry for entry in entries}
            if len(entries) != len(snapshot[collection]):
                raise ValueError(f"Duplicate ID in {collection}")
        self.validate(snapshot)
        return snapshot

    @staticmethod
    def validate(snapshot: dict) -> None:
        for collection in ("models", "mcp_servers"):
            aliases = [record.alias.lower() for record in snapshot[collection].values()]
            if len(aliases) != len(set(aliases)):
                raise ValueError(f"Duplicate gateway alias in {collection}")
        for agent in snapshot["agents"].values():
            collection = {"chat_completions": "models", "mcp": "mcp_servers", "rest": "rest_servers"}.get(agent.protocol)
            connections = snapshot.get(collection, {})
            if agent.connection and agent.connection not in connections:
                raise ValueError(f"Agent {agent.id} references a missing connection")
            if agent.enabled:
                if agent.protocol not in ("chat_completions", "mcp"):
                    raise ValueError(f"Agent {agent.id} uses an inactive protocol")
                connection = connections.get(agent.connection)
                if not connection or not connection.enabled or (agent.protocol == "mcp" and not agent.tool):
                    raise ValueError(f"Agent {agent.id} needs an enabled connection and, for MCP, a tool")

    def save(self, collection: Collection, record_id: str, item: Record | None) -> None:
        candidate = {key: dict(values) for key, values in self.snapshot.items()}
        if item is None:
            del candidate[collection][record_id]
        else:
            candidate[collection][record_id] = item
        self.validate(candidate)
        if collection == "agents":
            entries = [record.model_dump(mode="json", exclude_none=True) for record in candidate["agents"].values()]
            write_atomic(self.agent_file, yaml.safe_dump({"agents": entries}, sort_keys=False))
        else:
            path = self.directories[collection] / f"{record_id}.json"
            if item is None:
                path.unlink()
            else:
                write_atomic(path, item.model_dump_json(indent=2, exclude_none=True) + "\n")
        self.snapshot = candidate


# Compatibility for existing imports; new code uses ConnectorCatalog.
Registry = ConnectorCatalog
