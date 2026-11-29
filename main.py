from contextlib import asynccontextmanager

from chainlit.utils import mount_chainlit
from fastapi import FastAPI
from dotenv import load_dotenv

from app.api.admin import router as admin_router
from app.api.diagnostics import router as diagnostics_router
from app.api.routes import router
from app.runtime import runtime
from app.settings import ROOT
from app.services.telemetry import flush
from app.services.startup import report


@asynccontextmanager
async def lifespan(app):
    app.state.startup_resources = await report(runtime())
    try:
        yield
    finally:
        flush()


load_dotenv(ROOT / ".env")

app = FastAPI(title="AgentOrc", lifespan=lifespan)
app.include_router(router)
app.include_router(admin_router)
app.include_router(diagnostics_router)
mount_chainlit(app=app, target=str(ROOT / "frontend" / "chat.py"), path="/chat")
