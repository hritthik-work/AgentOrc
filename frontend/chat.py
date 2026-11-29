import chainlit as cl

from app.services import auth
from app.orchestration.service import Context
from app.runtime import runtime


@cl.password_auth_callback
def login(username: str, password: str):
    identity = auth.identity_provider.authenticate(username, password)
    if identity and "chat" in identity.roles:
        return cl.User(identifier=identity.username, metadata={"provider": "credentials", "roles": sorted(identity.roles)})


@cl.data_layer
def data_layer():
    return runtime().history


@cl.on_chat_resume
async def resume(thread):
    user = cl.user_session.get("user")
    runtime().history.load_session(thread["id"], user.id)


@cl.on_message
async def on_message(message: cl.Message):
    prompt = message.content.strip()
    if not prompt or len(prompt) > 16000:
        await cl.Message(content="Enter a message between 1 and 16,000 characters.").send()
        return

    app = runtime()
    user = cl.user_session.get("user")
    thread_id = cl.context.session.thread_id
    identity = auth.identity_provider.resolve(user.identifier) if user else None
    if identity is None or "chat" not in identity.roles:
        await cl.Message(content="Sign in again to continue.").send()
        return
    async with app.history.thread_lock(thread_id):
        await app.history.update_thread(thread_id, user_id=user.id)
        session = app.history.load_session(thread_id, user.id)
        result = await app.orchestrator.execute(
            Context(identity, prompt, await app.history.messages(session), thread_id),
        )
        await app.history.save_turn(session, user.id, prompt, result.reply)
        lines = [f"- Mode: {result.mode}", f"- Status: {result.status}", f"- Duration: {result.duration_ms} ms",
                 f"- Trace: {result.trace_id or 'unavailable'} ({result.trace_export})"]
        if result.intent:
            lines.append(f"- Intent: {result.intent}")
        if result.agent_name:
            lines.append(f"- Agent: {result.agent_name} ({result.protocol})")
        lines.extend(f"- {step.name}: {step.status}, {step.duration_ms} ms" for step in result.steps)
        if result.sources:
            lines.extend(["", "**Sources**", *(f"- <{source}>" for source in result.sources)])
        await cl.Message(
            content=f"{result.reply}\n\n**Execution**\n" + "\n".join(lines),
            metadata={"execution": result.model_dump(mode="json", exclude={"reply"})},
        ).send()
