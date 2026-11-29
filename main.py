from pathlib import Path

from chainlit.utils import mount_chainlit
from fastapi import FastAPI

from app.api.routes import router

app = FastAPI(title="AgentOrc")
app.include_router(router)

mount_chainlit(
    app=app,
    target=str(Path(__file__).resolve().parent / "frontend" / "chat.py"),
    path="/chat",
)
