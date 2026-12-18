"""无需新闻检索的本地工具。"""

import re
from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal, localcontext

HELP = (
    "我是 AI 掘金头条的新闻助手。除了查站内模拟新闻、看热点和追问报道，"
    "我还能查日期、星期和时间，做简单四则运算。接入本地模型后也可以解释基础概念。\n"
    "试试问我「明天星期几」「128 × 6 等于多少」或「什么是向量数据库」。"
    "我没有接入实时天气、行情或全网搜索。"
)
CALC = re.compile(
    r"(?:请|帮我)?(?:算一下|算算|计算)?([+-]?\d{1,15}(?:\.\d{1,8})?)"
    r"(加上?|减去?|乘以?|除以|[+＋\-−×*/÷])([+-]?\d{1,15}(?:\.\d{1,8})?)"
    r"(?:等于多少|是多少|等于几|=|等于)?"
)


def calculate(match):
    left, op, right = match.groups()
    a, b = Decimal(left), Decimal(right)
    with localcontext() as ctx:
        ctx.prec = 48
        if op in ("+", "＋", "加", "加上"):
            value = a + b
        elif op in ("-", "−", "减", "减去"):
            value = a - b
        elif op in ("*", "×", "乘", "乘以"):
            value = a * b
        elif not b:
            return "除数不能为 0。"
        else:
            value = a / b
            if value * b != a or value.as_tuple().exponent < -16:
                return f"{left} ÷ {right} ≈ {value:.12g}"
        return f"{left} {op} {right} = {value.normalize():f}"


def clock(question: str, offset: int, now: datetime | None = None):
    if "北京时间" in question:
        offset = 480
    local = (now or datetime.now(UTC)).astimezone(timezone(timedelta(minutes=offset)))
    day = next((d for d in ("昨天", "明天", "后天") if d in question), "今天")
    date = local.date() + timedelta(
        days={"昨天": -1, "今天": 0, "明天": 1, "后天": 2}[day]
    )
    result = f"{day}是{date.year}年{date.month}月{date.day}日，星期{'一二三四五六日'[date.weekday()]}。"
    if day == "今天" and re.search(r"几点|时间|时刻|几时", question):
        zone = local.strftime("%z")
        result += f"现在是 {local:%H:%M}（UTC{zone[:3]}:{zone[3:]}）。"
    return result


def direct(question: str, offset: int):
    text = re.sub(r"[\s，,。！？!?]", "", question)
    if text in ("你好", "您好", "嗨", "hi", "hello", "在吗"):
        return "你好！" + HELP
    if re.fullmatch(
        r"(?:请问)?(?:你|您)?(?:除了?问?新闻(?:之外|以外)?(?:你|您)?)?(?:还|都)?"
        r"(?:(?:能|可以|会)(?:帮我)?(?:干|做)?点?(?:什么|啥)|有什么功能|有什么用|是谁)"
        r"(?:呢|呀|啊)?|帮助",
        text,
    ):
        return HELP
    if re.fullmatch(
        r"(?:请问|告诉我)?(?:今天|明天|昨天|后天)?(?:现在)?(?:北京时间|当地时间)?(?:是)?"
        r"(?:几月几号|几月几日|几号|几日|星期几|周几|礼拜几|几时|几点|几点几分|什么日期|多少号|日期|时间|北京时间)"
        r"(?:了|呢|呀|啊|吗)?",
        text,
    ):
        return clock(text, offset)
    if match := CALC.fullmatch(re.sub(r"\s+", "", question).rstrip("？?。")):
        return calculate(match)
    return None
