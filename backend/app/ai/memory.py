"""账号偏好只接受当前用户的明确指令，模型和新闻正文都无权写入。"""

import json
import re

import httpx
from sqlalchemy import select
from sqlalchemy.dialects.mysql import insert

from app.models import Chat, ChatMessage, ChatPreference

NAME = r"[\w·-]{1,24}?"
# 仅匹配完整的起名请求。询问旧名字、转述、否定和仅限本轮的请求不写入。
ASSIGN = re.compile(
    r"(?:请|帮我)?(?:记住[，,：: ]*)?(?:以后|从现在开始)?"
    r"(?P<who>你叫我|我叫你|你叫|叫我|我叫|你(?:可以|能)?称呼我为?|"
    r"我(?:可以|能|能不能|能否|想)(?:叫你|称呼你为?)|你(?:可以|能)叫我|你的名字是|我的名字是)"
    r"\s*[「“\"]?(?P<name>" + NAME + r")[」”\"]?(?:好吗|可以吗|行吗|吗|吧)?"
)


def command(question: str) -> tuple[dict, str] | None:
    text = question.strip().rstrip("。！!？?")
    if text in {"忘记称呼", "清除称呼", "忘记所有称呼"}:
        return {
            "user_name": None,
            "assistant_name": None,
        }, "已清除账号保存的称呼。历史消息仍会保留。"
    match = ASSIGN.fullmatch(text)
    if not match:
        return None
    who, name = match.group("who", "name")
    if who in {"我叫", "你叫", "你的名字是", "我的名字是", "我叫你"} and not re.match(
        r"(?:请|帮我)?记住|以后|从现在开始", text
    ):
        return None
    if re.search(
        r"起床|帮忙|帮我|看看|查询|回答|就行|就好|什么|怎么|啥|哪|谁|名字|昵称|称呼|可以|记得|以前|刚才|本次|这次|对话|不要|别叫|[吗呢吧呀啊]$",
        name,
    ):
        return None
    role = (
        "assistant_name"
        if who.endswith(("你", "你为")) or who in {"你叫", "你的名字是"}
        else "user_name"
    )
    return assignment(role, name)


def assignment(role, name):
    if role == "assistant_name":
        return {"assistant_name": name}, f"好呀，以后就叫我{name}吧。新对话里也会记住。"
    return {"user_name": name}, f"记住了，{name}。新对话里我也会这样称呼你。"


def recall(question: str, preferences: dict) -> str | None:
    text = re.sub(r"[\s，,。！？!?]", "", question)
    if (name := preferences.get("assistant_name")) and re.fullmatch(
        r"(?:你好|嗨)?(?:你还记得|你记得)?(?:你叫什么(?:名字)?|你的(?:名字|昵称)是什么|"
        r"我(?:之前|以前|刚才|给你|平时|应该|都)?(?:叫你|称呼你为?)(?:的昵称是)?什么|我叫的昵称是什么|我给你取的名字是什么|我给你起的(?:名字|昵称)是什么)(?:吗|呢)?",
        text,
    ):
        return f"你给我起的名字是{name}。"
    if (name := preferences.get("user_name")) and re.fullmatch(
        r"(?:你还记得|你记得)?(?:我叫什么(?:名字)?|你(?:怎么|应该怎么)称呼我|我的昵称是什么)(?:吗|呢)?",
        text,
    ):
        return f"你让我叫你{name}。"
    return None


async def interpret(client, question):
    """用当前这一句话识别非标准起名表达，不向模型提供历史、账号或写入权限。"""
    if not client.settings.strata_key or not re.search(
        r"叫|称呼|起名|取名|昵称|名字|改名|喊", question
    ):
        return None
    if re.search(
        r"什么|怎么|啥|谁|记得|以前|之前|刚才|本次|这次|这轮|本轮|本对话|仅限|暂时|不要|别叫|不想|假如|如果|假设|新闻|报道|翻译|忘记|清除|只在|有人说",
        question,
    ):
        return None
    rules = """识别用户是否正在明确给自己或助手指定一个固定称呼。仅输出 JSON 对象。
给助手起名或询问是否可以这样叫你用 {"role":"assistant_name","name":"昵称原文"}。
要求你称呼用户用 {"role":"user_name","name":"昵称原文"}。
询问旧称呼、普通自我介绍、仅本轮使用、转述、否定、提及第三者、非起名任务、含糊不清时返回 {}。
昵称必须逐字摘自用户输入，不含语气词。"""
    try:
        async with client.request(
            [
                {"role": "system", "content": rules},
                {"role": "user", "content": question},
            ],
            response_format={"type": "json_object"},
            stream=False,
            max_tokens=80,
            timeout=8,
        ) as response:
            response.raise_for_status()
            choice = json.loads(await response.aread())["choices"][0]
            if choice["finish_reason"] != "stop":
                return None
            result = json.loads(choice["message"]["content"])
    except (httpx.HTTPError, ValueError, KeyError, TypeError, IndexError):
        return None
    if not isinstance(result, dict) or result.get("role") not in (
        "assistant_name",
        "user_name",
    ):
        return None
    name = result.get("name")
    if isinstance(name, str) and name in question and re.fullmatch(NAME, name):
        return assignment(result["role"], name)
    return None


async def read(session, uid):
    row = await session.get(ChatPreference, uid)
    return (
        {"assistant_name": row.assistant_name, "user_name": row.user_name}
        if row
        else {}
    )


async def previous_alias(session, uid):
    # 兼容旧版未识别的起名请求。只查本人已有对话，不回填、不跨账号读取。
    rows = await session.scalars(
        select(ChatMessage.question)
        .join(Chat, Chat.id == ChatMessage.chat_id)
        .where(Chat.user_id == uid, ChatMessage.question.like("%我%你%"))
        .order_by(
            ChatMessage.created_at.desc(), Chat.id.desc(), ChatMessage.turn.desc()
        )
        .limit(30)
    )
    for text in rows:
        action = command(text)
        if action and action[0].get("assistant_name"):
            return {"assistant_name": action[0]["assistant_name"]}
    return {}


async def write(session, uid, changes):
    stmt = insert(ChatPreference).values(user_id=uid, **changes)
    await session.execute(stmt.on_duplicate_key_update(**changes))
