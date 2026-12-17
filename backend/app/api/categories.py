from typing import Annotated

from fastapi import APIRouter, Depends
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.redis import get_redis
from app.db.session import get_optional_session
from app.schemas.categories import CategoryItem
from app.schemas.response import ErrorResponse, Success
from app.services.categories import list_categories

router = APIRouter(prefix="/api/v1", tags=["新闻"])


@router.get(
    "/categories",
    summary="获取新闻分类",
    responses={code: {"model": ErrorResponse} for code in (500, 503)},
)
async def get_categories(
    session: Annotated[AsyncSession | None, Depends(get_optional_session)],
    redis: Annotated[Redis, Depends(get_redis)],
) -> Success[list[CategoryItem]]:
    """游客可访问。只返回启用的分类，按排序值和 ID 升序排列。"""
    items = await list_categories(session, redis)
    return Success[list[CategoryItem]](message="获取成功", data=items)
