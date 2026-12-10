"""阶段 3.0 Step 2：Evidence Schema 单元测试。

纯 Pydantic 层校验，不涉及 DB / HTTP。
Step 2 完成后这些测试全部通过；Step 3 再加 CRUD 业务层。
"""

import pytest
from pydantic import ValidationError

from app.schemas import (
    EvidenceCreate,
    EvidenceStatus,
    EvidenceType,
    EvidenceUpdate,
    EVIDENCE_STATUS_ALLOWED_NEXT,
)


# =====================================================================
# 合法创建数据
# =====================================================================

def test_create_all_required():
    """所有必填字段齐全 → 通过。"""
    obj = EvidenceCreate(
        challenge_id=10,
        name="用户访谈 5 人",
        evidence_type="interview",
    )
    assert obj.challenge_id == 10
    assert obj.hypothesis_idx is None
    assert obj.source is None
    assert obj.summary is None
    # project_id 不允许提交（Schema 里没有这个字段 → extra="forbid" 保证）
    with pytest.raises(ValidationError):
        EvidenceCreate(
            challenge_id=10,
            name="x",
            evidence_type="doc",
            project_id=99,  # ← 前端不应该传这个
        )


def test_create_with_all_optional():
    """所有可选字段都传了 → 通过。"""
    obj = EvidenceCreate(
        challenge_id=10,
        hypothesis_idx=2,
        name="竞品功能拆解报告",
        evidence_type="competitor",
        source="https://example.com/competitor",
        summary="对方已实现 A/B/C 功能，定价 99 元/月",
    )
    assert obj.hypothesis_idx == 2
    assert obj.source == "https://example.com/competitor"
    assert obj.summary is not None and "A/B/C" in obj.summary  # summary 里有的是功能描述


def test_create_hypothesis_idx_explicit_null():
    """hypothesis_idx 显式传 null → 通过（允许"属于 Challenge 但不针对某条具体假设"）。"""
    obj = EvidenceCreate(
        challenge_id=10,
        hypothesis_idx=None,
        name="行业整体报告",
        evidence_type="doc",
    )
    assert obj.hypothesis_idx is None


def test_create_hypothesis_idx_zero_is_valid():
    """hypothesis_idx=0 有效（索引从 0 开始）。"""
    obj = EvidenceCreate(challenge_id=10, hypothesis_idx=0, name="x", evidence_type="data")
    assert obj.hypothesis_idx == 0


# =====================================================================
# 缺少必填字段
# =====================================================================

@pytest.mark.parametrize("partial", [
    {"challenge_id": 10, "name": "x"},          # 缺 evidence_type
    {"challenge_id": 10, "evidence_type": "doc"}, # 缺 name
    {"name": "x", "evidence_type": "doc"},        # 缺 challenge_id
])
def test_create_missing_required(partial):
    with pytest.raises(ValidationError):
        EvidenceCreate(**partial)


def test_create_name_empty_string_rejected():
    with pytest.raises(ValidationError):
        EvidenceCreate(challenge_id=10, name="", evidence_type="doc")


def test_create_challenge_id_zero_rejected():
    with pytest.raises(ValidationError):
        EvidenceCreate(challenge_id=0, name="x", evidence_type="doc")


def test_create_hypothesis_idx_negative_rejected():
    with pytest.raises(ValidationError):
        EvidenceCreate(challenge_id=10, hypothesis_idx=-1, name="x", evidence_type="doc")


# =====================================================================
# 枚举非法值
# =====================================================================

def test_create_bad_evidence_type_rejected():
    with pytest.raises(ValidationError):
        EvidenceCreate(challenge_id=10, name="x", evidence_type="unknown_type")


def test_create_extra_field_forbidden():
    with pytest.raises(ValidationError):
        EvidenceCreate(
            challenge_id=10,
            name="x",
            evidence_type="doc",
            created_at="2026-01-01T00:00:00",  # ← ORM 字段，Schema 拒绝
        )


# =====================================================================
# 字段长度超限
# =====================================================================

def test_create_name_too_long():
    with pytest.raises(ValidationError):
        EvidenceCreate(
            challenge_id=10,
            name="x" * 201,  # 200 上限
            evidence_type="doc",
        )


def test_create_source_too_long():
    with pytest.raises(ValidationError):
        EvidenceCreate(
            challenge_id=10, name="x", evidence_type="doc",
            source="y" * 301,  # 300 上限
        )


def test_create_summary_too_long():
    with pytest.raises(ValidationError):
        EvidenceCreate(
            challenge_id=10, name="x", evidence_type="doc",
            summary="z" * 2001,  # 2000 上限
        )


# =====================================================================
# EvidenceUpdate 的 model_fields_set 语义
# =====================================================================

def test_update_field_not_submitted_not_in_set():
    """字段不在请求体中 → model_fields_set 不包含它。"""
    patch = EvidenceUpdate(name="新名")
    assert "name" in patch.model_fields_set
    assert "source" not in patch.model_fields_set
    assert "summary" not in patch.model_fields_set
    assert "status" not in patch.model_fields_set


def test_update_field_explicit_null_is_in_set():
    """字段显式传 null → model_fields_set 包含它（即使值是 None）。"""
    patch = EvidenceUpdate(source=None, summary=None)
    assert "source" in patch.model_fields_set
    assert "summary" in patch.model_fields_set
    assert patch.source is None
    assert patch.summary is None


def test_update_source_explicit_null_allowed():
    """source 显式 null → Schema 层通过（业务层会把 null 写入 DB 清空字段）。"""
    patch = EvidenceUpdate(source=None)
    assert patch.source is None
    assert "source" in patch.model_fields_set


def test_update_summary_explicit_null_allowed():
    """summary 显式 null → Schema 层通过。"""
    patch = EvidenceUpdate(summary=None)
    assert patch.summary is None


def test_update_hypothesis_idx_explicit_null_allowed():
    """hypothesis_idx 显式 null → Schema 层通过（解除与具体假设的关联）。"""
    patch = EvidenceUpdate(hypothesis_idx=None)
    assert patch.hypothesis_idx is None


def test_update_name_explicit_null_not_rejected_by_schema():
    """name 显式 null → Schema 层**不报错**（留给业务层基于 model_fields_set + null 值拒绝）。"""
    patch = EvidenceUpdate(name=None)  # Schema 层通过
    assert patch.name is None
    assert "name" in patch.model_fields_set  # 业务层检测到：name 在 set 里且值为 None → 422


def test_update_status_explicit_null_not_rejected_by_schema():
    """status 显式 null → Schema 层不报错（留给业务层拒绝）。"""
    patch = EvidenceUpdate(status=None)
    assert patch.status is None


def test_update_name_bad_type_rejected():
    """name 不是字符串也不是 null → Schema 层报错。"""
    with pytest.raises(ValidationError):
        EvidenceUpdate(name=123)


def test_update_status_bad_enum_rejected():
    with pytest.raises(ValidationError):
        EvidenceUpdate(status="unknown_status")


def test_update_evidence_type_bad_enum_rejected():
    with pytest.raises(ValidationError):
        EvidenceUpdate(evidence_type="unknown")


# =====================================================================
# 状态转换白名单常量
# =====================================================================

def test_status_whitelist_self_consistent():
    """白名单不应该出现自矛盾（如 pending→pending、verified→verified 无意义）。"""
    for status, allowed in EVIDENCE_STATUS_ALLOWED_NEXT.items():
        assert status not in allowed, f"{status} 不应该能转到自己"

    # 关键转换必须存在
    assert EvidenceStatus.pending.value in EVIDENCE_STATUS_ALLOWED_NEXT
    assert EvidenceStatus.in_progress.value in EVIDENCE_STATUS_ALLOWED_NEXT["pending"]
    assert EvidenceStatus.verified.value in EVIDENCE_STATUS_ALLOWED_NEXT["in_progress"]
    assert EvidenceStatus.not_passed.value in EVIDENCE_STATUS_ALLOWED_NEXT["in_progress"]
    assert EvidenceStatus.in_progress.value in EVIDENCE_STATUS_ALLOWED_NEXT["verified"]
    assert EvidenceStatus.in_progress.value in EVIDENCE_STATUS_ALLOWED_NEXT["not_passed"]


# =====================================================================
# 正向枚举值测试（EvidenceType）
# =====================================================================

@pytest.mark.parametrize("val", ["survey", "interview", "competitor", "doc", "data", "other"])
def test_create_all_evidence_types(val):
    obj = EvidenceCreate(challenge_id=1, name="x", evidence_type=val)
    assert isinstance(obj.evidence_type, EvidenceType)
