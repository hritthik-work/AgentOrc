from typing import Annotated

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, StringConstraints

from app.services.auth import Identity, chat_identity
from app.orchestration.service import Context, Result
from app.runtime import runtime

router = APIRouter()


class ChatRequest(BaseModel):
    message: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=16000)]


@router.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@router.post("/api/chat", responses={502: {"model": Result}, 503: {"model": Result}})
async def chat(request: ChatRequest, response: Response, identity: Annotated[Identity, Depends(chat_identity)]) -> Result:
    result = await runtime().orchestrator.execute(Context(identity, request.message))
    if result.status == "error":
        response.status_code = 502
    elif result.status == "misconfigured":
        response.status_code = 503
    return result
