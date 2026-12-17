from typing import Annotated

from fastapi import Path

NewsId = Annotated[int, Path(gt=0, le=2**64 - 1)]
