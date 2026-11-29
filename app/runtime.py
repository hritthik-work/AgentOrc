from dataclasses import dataclass
from functools import cache

from app.orchestration.gateway import Gateway
from app.orchestration.catalog import ConnectorCatalog
from app.orchestration.service import Orchestrator
from app.persistence.history import History, prepare_database
from app.settings import Settings
from app.services.telemetry import configure


@dataclass
class Runtime:
    registry: ConnectorCatalog
    gateway: Gateway
    history: History
    orchestrator: Orchestrator


@cache
def runtime():
    settings = Settings.load()
    registry = ConnectorCatalog(settings.root)
    gateway = Gateway(settings)
    if settings.database == settings.root / "db/history.sqlite3":
        prepare_database(settings.database, settings.root / ".agentorc/history.sqlite3")
    history = History(settings.database)
    orchestrator = Orchestrator(registry, gateway, configure(), history.registrations)
    return Runtime(registry, gateway, history, orchestrator)
