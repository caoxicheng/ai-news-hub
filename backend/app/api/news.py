from typing import Annotated

from fastapi import APIRouter, Depends, Query
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.redis import get_redis
from app.db.session import get_session
from app.schemas.news import NewsListItem, NewsQuery
from app.schemas.response import ErrorResponse, Page, Success
from app.services.news import hot_news, list_news

router = APIRouter(prefix="/api/v1/news", tags=["新闻"])


@router.get(
    "",
    summary="获取新闻列表",
    responses={code: {"model": ErrorResponse} for code in (400, 404, 422, 500, 503)},
)
async def get_news(
    query: Annotated[NewsQuery, Query()],
    session: Annotated[AsyncSession, Depends(get_session)],
    redis: Annotated[Redis, Depends(get_redis)],
) -> Success[Page[NewsListItem]]:
    """默认推荐最新新闻。可按分类和标题关键词筛选，翻页时带上 next_cursor，切换筛选后重置游标。"""
    page = await list_news(session, redis, query)
    return Success[Page[NewsListItem]](message="获取成功", data=page)


@router.get(
    "/hot",
    summary="获取热点新闻",
    responses={code: {"model": ErrorResponse} for code in (500, 503)},
)
async def get_hot_news(
    session: Annotated[AsyncSession, Depends(get_session)],
    redis: Annotated[Redis, Depends(get_redis)],
) -> Success[list[NewsListItem]]:
    """游客可访问。按累计阅读量降序取前 20 条，阅读量相同时 ID 较大的排在前面。"""
    items = await hot_news(session, redis)
    return Success[list[NewsListItem]](message="获取成功", data=items)
