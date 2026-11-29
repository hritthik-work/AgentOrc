import asyncio

import chainlit as cl

from app.services.chat import (
    ChatConfigurationError,
    ChatProviderError,
    get_agent,
    reply_to,
)


@cl.on_chat_start
async def start_chat() -> None:
    cl.user_session.set("agent_lock", asyncio.Lock())


@cl.on_message
async def on_message(message: cl.Message) -> None:
    prompt = message.content.strip()
    if not prompt:
        await cl.Message(content="Enter a message to continue.").send()
        return

    async with cl.user_session.get("agent_lock"):
        try:
            session = cl.user_session.get("agent_session")
            if session is None:
                session = get_agent().create_session()
                cl.user_session.set("agent_session", session)
            reply = await reply_to(prompt, session)
        except (ChatConfigurationError, ChatProviderError) as error:
            reply = str(error)
        await cl.Message(content=reply).send()
