from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.params import NewsId
from app.db.redis import get_redis
from app.db.session import get_session
from app.dependencies.auth import AuthenticatedUser, get_optional_user
from app.dependencies.rate_limit import check_limit
from app.schemas.news import NewsDetail, NewsListItem, NewsQuery
from app.schemas.response import ErrorResponse, Page, Success
from app.services.news import get_detail, hot_news, list_news, related_news
from app.services.views import record_view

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


@router.get(
    "/{news_id}",
    openapi_extra={"security": [{}]},
    summary="获取新闻详情",
    responses={
        code: {"model": ErrorResponse} for code in (401, 403, 404, 422, 500, 503)
    },
)
async def get_news_detail(
    news_id: NewsId,
    response: Response,
    user: Annotated[AuthenticatedUser | None, Depends(get_optional_user)],
    session: Annotated[AsyncSession, Depends(get_session)],
    redis: Annotated[Redis, Depends(get_redis)],
) -> Success[NewsDetail]:
    """游客可读。携带 Bearer 令牌时返回本人的收藏状态。读取详情不增加阅读量。"""
    if user is not None:
        # 结束认证查询的只读事务，避免等待 Redis 时占用数据库连接。
        await session.rollback()
    detail = await get_detail(session, redis, news_id, user.id if user else None)
    response.headers["Cache-Control"] = "private, no-store"
    return Success[NewsDetail](message="获取成功", data=detail)


@router.get(
    "/{news_id}/related",
    summary="获取相关推荐",
    responses={code: {"model": ErrorResponse} for code in (404, 422, 500, 503)},
)
async def get_related_news(
    news_id: NewsId,
    session: Annotated[AsyncSession, Depends(get_session)],
    redis: Annotated[Redis, Depends(get_redis)],
) -> Success[list[NewsListItem]]:
    """公开访问。返回同分类最新的 5 篇已发布新闻，排除当前文章。分类禁用时返回空数组。"""
    items = await related_news(session, redis, news_id)
    return Success[list[NewsListItem]](message="获取成功", data=items)


@router.post(
    "/{news_id}/views",
    openapi_extra={"security": [{}]},
    summary="上报一次新闻浏览",
    responses={
        code: {"model": ErrorResponse} for code in (401, 403, 404, 422, 429, 500, 503)
    },
)
async def report_view(
    news_id: NewsId,
    request: Request,
    user: Annotated[AuthenticatedUser | None, Depends(get_optional_user)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Success[None]:
    """正文成功展示后调用一次，无需请求体。每次成功上报均计数，超时不要自动重试。"""
    if user is not None:
        # 先释放认证查询的连接，再等待 Redis 限流并开启写事务。
        await session.rollback()
        identity = f"user:{user.id}"
    else:
        ip = request.client.host if request.client else "unknown"
        identity = f"ip:{ip}"
    await check_limit(request, f"rate:views:{identity}", request.app.state.view_limit)
    await record_view(session, news_id, user.id if user else None)
    return Success[None](message="上报成功", data=None)
