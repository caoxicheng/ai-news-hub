from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Category


async def list_enabled(session: AsyncSession):
    statement = (
        select(Category.id, Category.name)
        .where(Category.is_enabled == 1)
        .order_by(Category.sort_order, Category.id)
    )
    return (await session.execute(statement)).all()
