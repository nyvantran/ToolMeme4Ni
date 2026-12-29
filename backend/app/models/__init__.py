"""Public exports cho tầng ORM Models (backend.app.models)."""

from __future__ import annotations

from sqlalchemy.orm import configure_mappers

from backend.app.models.base import Base
from backend.app.models.config import Config
from backend.app.models.img import Img

configure_mappers()

__all__ = ["Base", "Config", "Img"]
