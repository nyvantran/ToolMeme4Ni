"""Unit tests cho các ORM model Config và Img."""

from __future__ import annotations

from sqlalchemy import LargeBinary, inspect

from backend.app.models import Base, Config, Img


def test_config_table_schema_and_repr() -> None:
    mapper = inspect(Config)
    table = Config.__table__

    assert Config.__tablename__ == "config"
    assert set(table.columns.keys()) == {"id", "var", "value"}
    assert mapper.primary_key[0].name == "id"

    assert table.c.var.nullable is False
    assert table.c.var.unique is True
    assert table.c.var.index is True
    assert table.c.value.nullable is True

    cfg = Config(id=1, var="api_key", value="super-secret-value")
    rendered = repr(cfg)
    assert "api_key" in rendered
    assert "super-secret-value" not in rendered


def test_img_table_schema_and_repr() -> None:
    mapper = inspect(Img)
    table = Img.__table__

    assert Img.__tablename__ == "img"
    assert set(table.columns.keys()) == {"id", "path", "emb"}
    assert mapper.primary_key[0].name == "id"

    assert table.c.path.nullable is False
    assert table.c.path.unique is True
    assert table.c.path.index is True
    assert table.c.emb.nullable is True
    assert isinstance(table.c.emb.type, LargeBinary)

    img_empty = Img(id=1, path="memes/cat.png", emb=None)
    assert "memes/cat.png" in repr(img_empty)
    assert "emb_bytes=None" in repr(img_empty)

    img_vec = Img(id=2, path="memes/dog.png", emb=b"\x00" * 12)
    assert "emb_bytes=12" in repr(img_vec)


def test_metadata_registers_both_tables() -> None:
    assert set(Base.metadata.tables.keys()) == {"config", "img"}
