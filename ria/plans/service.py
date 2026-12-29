"""T5 方案库接口桩（由 T5 实现，签名冻结）。"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping, Optional, Sequence

from ria.contracts import (
    ComparisonResult,
    Confirmation,
    PlanVersion,
)


class PlanService:
    """SQLite 方案库：plans / versions / confirmations。

    默认数据库路径取环境变量 RIA_DB_PATH（缺省 data/ria.db）；测试必须传 tmp_path。
    """

    def __init__(self, db_path: str | Path | None = None) -> None:
        self.db_path = Path(db_path) if db_path else None

    # ---- 方案 ----
    def create_plan(
        self, name: str, *, category: str = "", brand: str = "", notes: str = ""
    ) -> str:
        """创建方案，返回 plan_id。"""
        raise NotImplementedError("PlanService.create_plan 由 T5 实现")

    def list_plans(self) -> list[dict[str, Any]]:
        raise NotImplementedError("PlanService.list_plans 由 T5 实现")

    def get_plan(self, plan_id: str) -> Optional[dict[str, Any]]:
        raise NotImplementedError("PlanService.get_plan 由 T5 实现")

    # ---- 版本 ----
    def save_version(
        self,
        plan_id: str,
        *,
        label: str = "",
        profile: Any = None,
        site: Any = None,
        candidate_sites: Optional[Sequence[Any]] = None,
        snapshot: Any = None,
        params: Any = None,
        assumptions: Optional[Sequence[Any]] = None,
        revenue: Any = None,
        calc: Any = None,
        parent_version_id: Optional[str] = None,
        confirmed: bool = False,
        confirmations: Optional[Sequence[Confirmation | Mapping[str, Any]]] = None,
        notes: str = "",
        extra: Optional[Mapping[str, Any]] = None,
    ) -> PlanVersion:
        """保存新版本（version_no 自动递增 v1…），返回 PlanVersion。"""
        raise NotImplementedError("PlanService.save_version 由 T5 实现")

    def list_versions(self, plan_id: str) -> list[PlanVersion]:
        raise NotImplementedError("PlanService.list_versions 由 T5 实现")

    def get_version(self, version_id: str) -> Optional[PlanVersion]:
        raise NotImplementedError("PlanService.get_version 由 T5 实现")

    def confirm_version(
        self, version_id: str, confirmations: Optional[Sequence[Confirmation | Mapping[str, Any]]] = None
    ) -> PlanVersion:
        """把 draft 版本标记为 confirmed，并记录确认审计。"""
        raise NotImplementedError("PlanService.confirm_version 由 T5 实现")

    # ---- 对比 / 回退 / 应用 ----
    def compare(
        self, version_ids: Sequence[str], *, baseline: Optional[str] = None
    ) -> ComparisonResult:
        raise NotImplementedError("PlanService.compare 由 T5 实现")

    def rollback(
        self,
        plan_id: str,
        version_id: str,
        *,
        reason: str = "",
        confirmed: bool = False,
    ) -> PlanVersion:
        """复制指定旧版本内容生成新版本（永不删除/改写历史）。"""
        raise NotImplementedError("PlanService.rollback 由 T5 实现")

    def apply_version(
        self, version_id: str, confirmation: Optional[Confirmation | Mapping[str, Any]] = None
    ) -> PlanVersion:
        """仅接受已确认版本；未确认抛 RiaValidationError；成功写入确认审计。"""
        raise NotImplementedError("PlanService.apply_version 由 T5 实现")

    def list_confirmations(self, version_id: Optional[str] = None) -> list[Confirmation]:
        raise NotImplementedError("PlanService.list_confirmations 由 T5 实现")
