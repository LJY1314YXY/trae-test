"""
阶段1 —— Pydantic schema 单元测试

验证 ProjectCreate / ProjectUpdate / Response 的字段约束
不触发 HTTP 请求，直接构造 schema 实例
"""

import pytest
from decimal import Decimal

from backend.app.schemas.project import (
    ProjectCreate,
    ProjectUpdate,
)


# ---------------------------------------------------------------------------
# ProjectCreate 校验
# ---------------------------------------------------------------------------
def _base_create() -> dict:
    return {
        "name": "Test Project",
        "track": "digital_economy",
        "status": "idea",
    }


def test_create_minimal_ok():
    schema = ProjectCreate(**_base_create())
    assert schema.name == "Test Project"
    assert schema.track == "digital_economy"
    assert schema.status == "idea"
    assert schema.description is None


def test_create_full_ok():
    payload = _base_create() | {
        "description": "A " * 500,
        "team_name": "Team X",
        "team_size": 10,
        "budget_amount": Decimal("100000.00"),
        "budget_currency": "CNY",
        "target_market": "高校",
    }
    schema = ProjectCreate(**payload)
    assert schema.team_size == 10
    assert schema.budget_amount == Decimal("100000.00")


def test_create_missing_required():
    base = _base_create()
    base.pop("name")
    with pytest.raises(Exception):
        ProjectCreate(**base)


def test_create_empty_name():
    payload = _base_create() | {"name": "   "}
    with pytest.raises(Exception):
        ProjectCreate(**payload)


def test_create_name_too_long():
    payload = _base_create() | {"name": "x" * 201}
    with pytest.raises(Exception):
        ProjectCreate(**payload)


def test_create_invalid_track():
    payload = _base_create() | {"track": "not_real_track"}
    with pytest.raises(Exception):
        ProjectCreate(**payload)


def test_create_invalid_status():
    payload = _base_create() | {"status": "bankrupt"}
    with pytest.raises(Exception):
        ProjectCreate(**payload)


def test_create_team_size_zero():
    payload = _base_create() | {"team_size": 0}
    with pytest.raises(Exception):
        ProjectCreate(**payload)


def test_create_team_size_huge():
    payload = _base_create() | {"team_size": 2000}
    with pytest.raises(Exception):
        ProjectCreate(**payload)


def test_create_negative_budget():
    payload = _base_create() | {"budget_amount": Decimal("-100")}
    with pytest.raises(Exception):
        ProjectCreate(**payload)


def test_create_whitespace_stripped():
    schema = ProjectCreate(**_base_create() | {"name": "  padded  "})
    assert schema.name == "padded"


# ---------------------------------------------------------------------------
# ProjectUpdate 校验（所有字段可选）
# ---------------------------------------------------------------------------
def test_update_empty_ok():
    """Update 允许空体（全 None）"""
    schema = ProjectUpdate()
    assert schema.model_dump(exclude_unset=True) == {}


def test_update_single_field():
    schema = ProjectUpdate(status="seed")
    assert schema.status == "seed"
    assert schema.model_dump(exclude_unset=True) == {"status": "seed"}


def test_update_invalid_status():
    with pytest.raises(Exception):
        ProjectUpdate(status="nope")


def test_update_blank_name_rejected():
    with pytest.raises(Exception):
        ProjectUpdate(name="   ")


def test_update_invalid_budget():
    with pytest.raises(Exception):
        ProjectUpdate(budget_amount=Decimal("-500"))
