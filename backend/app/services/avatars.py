"""头像只保存重新编码的 WebP，文件名由服务端生成。"""

import logging
import re
from io import BytesIO
from pathlib import Path
from secrets import token_hex

from anyio import CapacityLimiter, to_thread
from PIL import Image, ImageOps
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import BusinessError, Error
from app.db.session import DatabaseUnavailable, transaction
from app.repositories import users

MAX_BYTES = 5 * 1024 * 1024
PREFIX = "/uploads/avatars/"
_limiter = CapacityLimiter(2)
logger = logging.getLogger(__name__)


def encode_avatar(data: bytes) -> bytes:
    if len(data) > MAX_BYTES:
        raise BusinessError(Error.AVATAR_TOO_LARGE)
    if not data:
        raise BusinessError(Error.AVATAR_INVALID)
    # 限制解码器范围，损坏的已知格式与不支持的文件分开处理。
    if not (
        data.startswith((b"\xff\xd8", b"\x89PNG"))
        or (data.startswith(b"RIFF") and data[8:12] == b"WEBP")
    ):
        raise BusinessError(Error.AVATAR_FORMAT)
    try:
        with Image.open(BytesIO(data), formats=("JPEG", "PNG", "WEBP")) as image:
            if image.width * image.height > 16_000_000 or getattr(
                image, "is_animated", False
            ):
                raise BusinessError(Error.AVATAR_INVALID)
            image.verify()
        with Image.open(BytesIO(data), formats=("JPEG", "PNG", "WEBP")) as image:
            oriented = ImageOps.exif_transpose(image)
            avatar = ImageOps.fit(
                oriented.convert("RGBA"), (256, 256), method=Image.Resampling.LANCZOS
            )
    except (
        Image.DecompressionBombError,
        OSError,
        SyntaxError,
        ValueError,
        OverflowError,
    ) as exc:
        raise BusinessError(Error.AVATAR_INVALID) from exc
    avatar.info.clear()
    output = BytesIO()
    avatar.save(output, format="WEBP", quality=85)
    return output.getvalue()


def save_avatar(directory: Path, data: bytes) -> str:
    encoded = encode_avatar(data)
    name = token_hex(16) + ".webp"
    target = directory / name
    with target.open("xb") as file:
        try:
            file.write(encoded)
            file.flush()
        except OSError:
            target.unlink(missing_ok=True)
            raise
    return PREFIX + name


async def cleanup(
    session: AsyncSession,
    directory: Path,
    path: str | None,
    *,
    pending_user_id: int | None = None,
) -> None:
    if not path or not re.fullmatch(r"/uploads/avatars/[0-9a-f]{32}\.webp", path):
        return
    try:
        async with transaction(session):
            referenced = await users.avatar_in_use(session, path, pending_user_id)
        if not referenced:
            await to_thread.run_sync((directory / Path(path).name).unlink)
    except FileNotFoundError:
        pass
    except (SQLAlchemyError, DatabaseUnavailable, OSError):
        # 无法确认引用时保留文件，清理异常不能改变已提交的结果。
        logger.warning("头像清理未完成 %s", path)


async def update_avatar(
    session: AsyncSession, directory: Path, user_id: int, auth_version: int, data: bytes
) -> str:
    try:
        path = await to_thread.run_sync(save_avatar, directory, data, limiter=_limiter)
    except OSError as exc:
        raise BusinessError(Error.UNAVAILABLE) from exc
    try:
        async with transaction(session):
            previous = await users.replace_avatar(session, user_id, auth_version, path)
            if previous is None:
                raise BusinessError(Error.SESSION_EXPIRED)
    except Exception:
        await cleanup(session, directory, path, pending_user_id=user_id)
        raise
    await cleanup(session, directory, previous.avatar)
    return path
