"""本体 schema 校验：value_type 白名单、关系类型命名、否定式断言会真变红。"""

from __future__ import annotations

import pytest

from ontic.domain.ontology import (
    TermType,
    ValidationError,
    create_term_type,
    validate_relation_type,
    validate_value_type,
)


@pytest.mark.asyncio
async def test_value_type_rejects_bool_and_unknown():
    with pytest.raises(ValidationError):
        validate_value_type("bool")
    with pytest.raises(ValidationError):
        validate_value_type("datetime")


@pytest.mark.asyncio
async def test_value_type_accepts_whitelist():
    for vt in ("string", "number", "integer", "number[]"):
        validate_value_type(vt)  # 不抛即通过


def test_relation_type_must_be_upper_snake():
    with pytest.raises(ValidationError):
        validate_relation_type("lowercase")
    with pytest.raises(ValidationError):
        validate_relation_type("IS_LOCATED_IN ")  # 尾随空格
    validate_relation_type("IS_LOCATED_IN")
    validate_relation_type("HAS_CHILD_123")


@pytest.mark.asyncio
async def test_create_term_type_rejects_bad_extra_field_type(conn):
    term_type = TermType(tenant_id="t1", value="Person", extra_fields={"age": "bool"})
    with pytest.raises(ValidationError):
        await create_term_type(conn, term_type)
