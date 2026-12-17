from datetime import datetime
from typing import Annotated

from sqlalchemy import FetchedValue, MetaData, text
from sqlalchemy.dialects.mysql import BIGINT, INTEGER, TINYINT
from sqlalchemy.orm import DeclarativeBase, mapped_column


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention={"fk": "fk_%(table_name)s_%(column_0_name)s"})


TABLE_OPTIONS = {
    "mysql_engine": "InnoDB",
    "mysql_charset": "utf8mb4",
    "mysql_collate": "utf8mb4_0900_ai_ci",
}

BigId = Annotated[int, mapped_column(BIGINT(unsigned=True))]
UInt = Annotated[int, mapped_column(INTEGER(unsigned=True))]
Flag = Annotated[int, mapped_column(TINYINT(unsigned=True), server_default=text("1"))]
CreatedAt = Annotated[datetime, mapped_column(server_default=text("CURRENT_TIMESTAMP"))]
UpdatedAt = Annotated[
    datetime,
    mapped_column(
        server_default=text("CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP"),
        server_onupdate=FetchedValue(),
    ),
]
