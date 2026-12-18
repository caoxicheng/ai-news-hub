import asyncio
import json
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, select, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai import agent, memory
from app.core.errors import BusinessError, Error
from app.db.session import get_session
from app.dependencies.auth import AuthenticatedUser, get_current_user
from app.dependencies.rate_limit import check_limit
from app.models import Chat, ChatMessage
from app.schemas.response import Success

router = APIRouter(prefix="/api/v1/users/me/chats", tags=["新闻问答"])
Owner = Annotated[AuthenticatedUser, Depends(get_current_user)]
DB = Annotated[AsyncSession, Depends(get_session)]
ChatId = Annotated[int, Path(gt=0, le=2**64 - 1)]


class Ask(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    question: str = Field(min_length=1, max_length=500)
    utc_offset_minutes: int = Field(default=480, ge=-720, le=840, strict=True)
    chat_id: str | None = Field(default=None, pattern=r"^[1-9][0-9]{0,19}$")
    turns: int = Field(default=0, ge=0, strict=True, le=2**32 - 2)


@router.get("")
async def chats(user: Owner, session: DB, response: Response) -> Success[list[dict]]:
    response.headers["Cache-Control"] = "private, no-store"
    rows = await session.scalars(
        select(Chat)
        .where(Chat.user_id == user.id)
        .order_by(Chat.updated_at.desc(), Chat.id.desc())
        .limit(50)
    )
    return Success(
        data=[{"id": str(r.id), "title": r.title, "turns": r.turns} for r in rows]
    )


async def load(session, uid, cid, limit):
    turns = await session.scalar(
        select(Chat.turns).where(Chat.id == cid, Chat.user_id == uid)
    )
    if turns is None:
        raise BusinessError(Error.CHAT_MISSING)
    rows = await session.scalars(
        select(ChatMessage)
        .where(ChatMessage.chat_id == cid)
        .order_by(ChatMessage.turn.desc())
        .limit(limit)
    )
    return turns, [
        {"question": r.question, "answer": r.answer, "sources": r.sources}
        for r in reversed(rows.all())
    ]


@router.get("/{chat_id}")
async def messages(
    chat_id: ChatId, user: Owner, session: DB, response: Response
) -> Success[dict]:
    response.headers["Cache-Control"] = "private, no-store"
    turns, items = await load(session, user.id, chat_id, 50)
    return Success(data={"turns": turns, "items": items})


@router.delete("/{chat_id}")
async def remove(chat_id: ChatId, user: Owner, session: DB) -> Success[None]:
    await session.execute(
        delete(Chat).where(Chat.user_id == user.id, Chat.id == chat_id)
    )
    await session.commit()
    return Success(data=None)


async def save(session, uid, cid, body, answer, sources, changes=None):
    async with session.begin():
        if cid is None:
            chat = Chat(user_id=uid, title=body.question[:80], turns=1)
            session.add(chat)
            await session.flush()
            cid = chat.id
        else:
            result = await session.execute(
                update(Chat)
                .where(Chat.id == cid, Chat.user_id == uid, Chat.turns == body.turns)
                .values(turns=Chat.turns + 1)
            )
            if result.rowcount != 1:
                raise BusinessError(Error.CHAT_CHANGED)
        if changes:
            await memory.write(session, uid, changes)
        session.add(
            ChatMessage(
                chat_id=cid,
                turn=body.turns + 1,
                question=body.question,
                answer=answer,
                sources=sources,
            )
        )
    return str(cid)


def event(kind, data):
    return (
        "data: " + json.dumps({"type": kind, "data": data}, ensure_ascii=False) + "\n\n"
    )


@router.post(
    "/stream",
    response_class=StreamingResponse,
    responses={200: {"content": {"text/event-stream": {}}}},
)
async def stream(body: Ask, request: Request, user: Owner, session: DB):
    await check_limit(request, f"rate:chat:{user.id}", 10)
    cid = int(body.chat_id) if body.chat_id else None
    if cid and cid >= 2**64:
        raise BusinessError(Error.BAD_REQUEST)
    turns, history = await load(session, user.id, cid, 12) if cid else (0, [])
    if body.turns != turns:
        raise BusinessError(Error.CHAT_CHANGED)
    preferences = await memory.read(session, user.id)
    command = memory.command(body.question)
    if (
        not preferences
        and not command
        and any(w in body.question for w in ("叫", "称呼", "昵称", "名字"))
    ):
        preferences = await memory.previous_alias(session, user.id)
    recalled = memory.recall(body.question, preferences)
    await session.rollback()

    if not command and not recalled:
        command = await memory.interpret(request.app.state.ai, body.question)

    async def events():
        lines = []
        sources = []
        try:
            if command:
                lines.append(command[1])
            elif recalled:
                lines.append(recalled)
                yield event(*agent.point(recalled))
            else:
                async with asyncio.timeout(120):
                    async for kind, data in agent.run(
                        request.app.state.ai,
                        session,
                        body.question,
                        history,
                        body.utc_offset_minutes,
                        preferences,
                    ):
                        if kind == "point":
                            lines.append(data["text"])
                            if data["source"]:
                                sources.append(data["source"])
                        yield event(kind, data)
            if await request.is_disconnected():
                return
            saved = await save(
                session,
                user.id,
                cid,
                body,
                "\n".join(lines),
                sources,
                command[0] if command else None,
            )
            if command:
                yield event(*agent.point(command[1]))
            yield event("done", {"id": saved, "turns": turns + 1})
        except BusinessError as exc:
            yield event("error", exc.error.message)
        except (*agent.FAILURES, SQLAlchemyError):
            yield event("error", "本轮未完成，请检查模型服务或重新加载会话。")

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "private, no-store", "X-Accel-Buffering": "no"},
    )
