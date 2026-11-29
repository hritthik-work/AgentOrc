import logging
import os
from functools import lru_cache

from agent_framework import Agent, AgentSession
from agent_framework.exceptions import ChatClientException
from agent_framework.openai import OpenAIChatCompletionClient
from dotenv import load_dotenv

logger = logging.getLogger(__name__)


class ChatConfigurationError(Exception):
    pass


class ChatProviderError(Exception):
    pass


@lru_cache(maxsize=1)
def get_agent() -> Agent:
    load_dotenv()
    base_url = os.getenv("LITELLM_BASE_URL", "").strip()
    api_key = os.getenv("LITELLM_API_KEY", "").strip()
    model = os.getenv("LITELLM_MODEL", "").strip()
    if not all((base_url, api_key, model)):
        raise ChatConfigurationError(
            "Set LITELLM_BASE_URL, LITELLM_API_KEY, and LITELLM_MODEL on the server."
        )

    return Agent(
        client=OpenAIChatCompletionClient(
            base_url=base_url,
            api_key=api_key,
            model=model,
        ),
        name="AgentOrc",
        instructions="You are a helpful assistant. Answer clearly and concisely.",
    )


async def reply_to(message: str, session: AgentSession | None = None) -> str:
    agent = get_agent()
    if session is None:
        session = agent.create_session()

    try:
        response = await agent.run(message, session=session)
    except ChatClientException as error:
        logger.warning("LiteLLM request failed (%s)", type(error).__name__)
        raise ChatProviderError("LiteLLM could not answer. Try again shortly.") from error

    reply = response.text.strip()
    if not reply:
        raise ChatProviderError("LiteLLM returned an empty reply. Try a different message.")
    return reply
