from typing import Annotated

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, StringConstraints

from app.services.chat import ChatConfigurationError, ChatProviderError, reply_to

router = APIRouter()


class ChatRequest(BaseModel):
    message: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class ChatResponse(BaseModel):
    reply: str


@router.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@router.post(
    "/api/chat",
    responses={
        502: {"description": "LiteLLM did not return a usable reply"},
        503: {"description": "LiteLLM configuration is missing"},
    },
)
async def chat(request: ChatRequest) -> ChatResponse:
    try:
        return ChatResponse(reply=await reply_to(request.message))
    except ChatConfigurationError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    except ChatProviderError as error:
        raise HTTPException(status_code=502, detail=str(error)) from error
