"""T5 方案库服务：SQLite 持久化（方案 / 版本 / 确认审计）、多版本对比、回退与应用。

关键约定：
- 每次操作独立连接 + 独立事务（:func:`ria.plans.schema.session`）；
  写入版本号的操作使用 ``immediate=True``（``BEGIN IMMEDIATE``）保证 version_no 单调且唯一；
- 传入的对象先规范为契约类型（``UserProfile`` / ``SiteSpec`` / ``CostParams`` /
  ``RevenueEstimate`` / ``CalcResult`` / ``Assumption`` / ``Confirmation``），
  写库时用 ``to_dict()`` 序列化为稳定紧凑 JSON，读回时用 ``from_dict()`` 还原；
- 版本历史只追加：回退 = 复制旧版本内容生成新版本（``parent_version_id`` 指向来源），
  不改写、不删除任何已有版本；
- 不存在 → :class:`RiaNotFoundError`；非法操作/输入 → :class:`RiaValidationError`（中文消息）。
"""
from __future__ import annotations

import math
import uuid
from collections.abc import Iterable, Mapping as MappingABC
from pathlib import Path
from typing import Any, Mapping, Optional, Sequence

from ria.contracts import (
    Assumption,
    CalcResult,
    ComparisonResult,
    Confirmation,
    CostParams,
    PlanVersion,
    RiaNotFoundError,
    RiaValidationError,
    RevenueEstimate,
    SiteSnapshot,
    SiteSpec,
    UserProfile,
    now_iso,
)
from ria.plans import schema
from ria.plans.compare import build_comparison

__all__ = ["PlanService"]

STATUS_DRAFT = "draft"
STATUS_CONFIRMED = "confirmed"
STATUS_APPLIED = "applied"

_PLAN_SELECT = """
SELECT p.plan_id, p.name, p.category, p.brand, p.notes, p.created_at, p.updated_at,
       (SELECT COUNT(*) FROM versions v WHERE v.plan_id = p.plan_id) AS version_count
FROM plans p
"""


def _new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:12]}"


def _parse_object(value: Any, cls: type, label: str) -> Any:
    """把 None / 契约对象 / 字典规范为契约对象；空字典视为未提供（None）。"""
    if value is None:
        return None
    if isinstance(value, cls):
        return value
    if isinstance(value, MappingABC):
        if not value:
            return None
        try:
            return cls.from_dict(value)
        except RiaValidationError:
            raise
        except Exception as exc:  # 契约 from_dict 的字段错误统一归一为校验错误
            raise RiaValidationError(f"{label}无法解析为 {cls.__name__}：{exc}") from exc
    raise RiaValidationError(
        f"{label}类型不合法：需要 {cls.__name__} 或字典，收到 {type(value).__name__}"
    )


def _normalize_profile(value: Any) -> UserProfile:
    if value is None:
        return UserProfile()
    if isinstance(value, UserProfile):
        return value
    if isinstance(value, MappingABC):
        try:
            return UserProfile.from_dict(value)
        except RiaValidationError:
            raise
        except Exception as exc:
            raise RiaValidationError(f"用户画像无法解析为 UserProfile：{exc}") from exc
    raise RiaValidationError(
        f"用户画像类型不合法：需要 UserProfile 或字典，收到 {type(value).__name__}"
    )


def _parse_list(values: Any, cls: type, label: str) -> list[Any]:
    """把 None / 序列规范为契约对象列表；None 项与空内容忽略。"""
    if values is None:
        return []
    if isinstance(values, (str, bytes, MappingABC)) or not isinstance(values, Iterable):
        raise RiaValidationError(f"{label}必须是列表")
    out: list[Any] = []
    for item in values:
        obj = _parse_object(item, cls, label)
        if obj is not None:
            out.append(obj)
    return out


def _normalize_confirmations(values: Any) -> list[Confirmation]:
    if values is None:
        return []
    if isinstance(values, (str, bytes, MappingABC)) or not isinstance(values, Iterable):
        raise RiaValidationError("确认记录必须是 Confirmation 列表或字典列表")
    out: list[Confirmation] = []
    for item in values:
        if isinstance(item, Confirmation):
            out.append(item)
        elif isinstance(item, MappingABC):
            try:
                out.append(Confirmation.from_dict(item))
            except RiaValidationError:
                raise
            except Exception as exc:
                raise RiaValidationError(f"确认记录无法解析为 Confirmation：{exc}") from exc
        else:
            raise RiaValidationError(
                f"确认记录类型不合法：需要 Confirmation 或字典，收到 {type(item).__name__}"
            )
    return out


def _normalize_extra(extra: Any) -> dict[str, Any]:
    if extra is None:
        return {}
    if not isinstance(extra, MappingABC):
        raise RiaValidationError("附加信息（extra）必须是字典")
    return dict(extra)


def _bind_confirmations(
    confirmations: Sequence[Confirmation], version_id: str, timestamp: str
) -> list[Confirmation]:
    """给外部传入的确认记录补齐 version_id 与时间戳（不覆盖已填值）。"""
    bound: list[Confirmation] = []
    for item in confirmations:
        bound.append(
            Confirmation(
                field_id=item.field_id,
                action=item.action or "confirm",
                timestamp=item.timestamp or timestamp,
                version_id=item.version_id or version_id,
                old_value=item.old_value,
                new_value=item.new_value,
                actor=item.actor or "user",
                note=item.note or "",
            )
        )
    return bound


def _status_confirmation(
    version_id: str,
    old_status: str,
    new_status: str,
    timestamp: str,
    *,
    action: str,
    note: str,
) -> Confirmation:
    """版本状态流转的审计记录（field_id 留空表示非字段级确认）。"""
    return Confirmation(
        field_id="",
        action=action,
        timestamp=timestamp,
        version_id=version_id,
        old_value=old_status,
        new_value=new_status,
        actor="user",
        note=note,
    )


def _row_to_plan(row: Any) -> dict[str, Any]:
    return {
        "plan_id": row["plan_id"],
        "name": row["name"],
        "category": row["category"],
        "brand": row["brand"],
        "notes": row["notes"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "version_count": int(row["version_count"]),
    }


def _row_to_version(row: Any) -> PlanVersion:
    data = {
        "version_id": row["version_id"],
        "plan_id": row["plan_id"],
        "version_no": row["version_no"],
        "label": row["label"],
        "parent_version_id": row["parent_version_id"],
        "status": row["status"],
        "profile": schema.loads(row["profile_json"], {}),
        "site": schema.loads(row["site_json"], None),
        "candidate_sites": schema.loads(row["candidate_sites_json"], []),
        "snapshot": schema.loads(row["snapshot_json"], None),
        "params": schema.loads(row["params_json"], None),
        "assumptions": schema.loads(row["assumptions_json"], []),
        "revenue": schema.loads(row["revenue_json"], None),
        "calc": schema.loads(row["calc_json"], None),
        "confirmations": schema.loads(row["confirmations_json"], []),
        "created_at": row["created_at"],
        "applied_at": row["applied_at"],
        "notes": row["notes"],
        "extra": schema.loads(row["extra_json"], {}),
    }
    return PlanVersion.from_dict(data)


def _row_to_confirmation(row: Any) -> Confirmation:
    return Confirmation(
        field_id=row["field_id"],
        action=row["action"],
        timestamp=row["timestamp"],
        version_id=row["version_id"],
        old_value=schema.loads(row["old_value_json"], None),
        new_value=schema.loads(row["new_value_json"], None),
        actor=row["actor"],
        note=row["note"],
    )


def _next_version_no(conn: Any, plan_id: str) -> int:
    row = conn.execute(
        "SELECT COALESCE(MAX(version_no), 0) AS max_no FROM versions WHERE plan_id = ?",
        (plan_id,),
    ).fetchone()
    return int(row["max_no"]) + 1


def _insert_version_row(conn: Any, version: PlanVersion) -> None:
    conn.execute(
        """
        INSERT INTO versions (
            version_id, plan_id, version_no, label, parent_version_id, status,
            profile_json, site_json, candidate_sites_json, snapshot_json, params_json,
            assumptions_json, revenue_json, calc_json, confirmations_json,
            created_at, applied_at, notes, extra_json
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            version.version_id,
            version.plan_id,
            version.version_no,
            version.label,
            version.parent_version_id,
            version.status,
            schema.dumps(version.profile),
            schema.dumps(version.site) if version.site is not None else None,
            schema.dumps(version.candidate_sites),
            schema.dumps(version.snapshot) if version.snapshot is not None else None,
            schema.dumps(version.params) if version.params is not None else None,
            schema.dumps(version.assumptions),
            schema.dumps(version.revenue) if version.revenue is not None else None,
            schema.dumps(version.calc) if version.calc is not None else None,
            schema.dumps(version.confirmations),
            version.created_at,
            version.applied_at,
            version.notes,
            schema.dumps(version.extra),
        ),
    )


def _insert_confirmation_rows(conn: Any, plan_id: str, confirmations: Sequence[Confirmation]) -> None:
    if not confirmations:
        return
    conn.executemany(
        """
        INSERT INTO confirmations (
            version_id, plan_id, field_id, action, timestamp,
            old_value_json, new_value_json, actor, note
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (
                item.version_id,
                plan_id,
                item.field_id,
                item.action,
                item.timestamp,
                schema.dumps(item.old_value) if item.old_value is not None else None,
                schema.dumps(item.new_value) if item.new_value is not None else None,
                item.actor,
                item.note,
            )
            for item in confirmations
        ],
    )


def _touch_plan(conn: Any, plan_id: str, timestamp: str) -> None:
    conn.execute("UPDATE plans SET updated_at = ? WHERE plan_id = ?", (timestamp, plan_id))


def _row_to_actual(row: Any) -> dict[str, Any]:
    """store_actuals 行 → 字典（extra_json 解析为 extra 字段）。"""
    return {
        "actual_id": row["actual_id"],
        "plan_id": row["plan_id"],
        "version_id": row["version_id"],
        "month": row["month"],
        "operating_days": float(row["operating_days"]),
        "actual_daily_customers": float(row["actual_daily_customers"]),
        "actual_aov": float(row["actual_aov"]),
        "actual_monthly_revenue": float(row["actual_monthly_revenue"]),
        "actual_delivery_share": (
            None
            if row["actual_delivery_share"] is None
            else float(row["actual_delivery_share"])
        ),
        "actual_material_cost": (
            None if row["actual_material_cost"] is None else float(row["actual_material_cost"])
        ),
        "actual_fixed_cost": (
            None if row["actual_fixed_cost"] is None else float(row["actual_fixed_cost"])
        ),
        "actual_monthly_total_cost": float(row["actual_monthly_total_cost"]),
        "actual_monthly_net_profit": float(row["actual_monthly_net_profit"]),
        "notes": str(row["notes"] or ""),
        "created_at": row["created_at"],
        "extra": schema.loads(row["extra_json"], {}),
    }


def _validate_actual_month(value: Any) -> str:
    text = str(value or "").strip()
    if len(text) != 6 or not text.isdigit():
        raise RiaValidationError(f"实绩月份需为 YYYYMM 六位数字（例如 202609），收到：{value!r}")
    month_no = int(text[4:6])
    if not 1 <= month_no <= 12:
        raise RiaValidationError(f"实绩月份 {text} 的月份部分需在 01~12 之间")
    return text


def _actual_number(
    value: Any,
    label: str,
    *,
    required: bool = True,
    min_value: Optional[float] = None,
    max_value: Optional[float] = None,
    allow_none: bool = False,
) -> Optional[float]:
    if value is None or (isinstance(value, str) and value.strip() == ""):
        if allow_none or not required:
            return None
        raise RiaValidationError(f"{label}不能为空")
    if isinstance(value, bool):
        raise RiaValidationError(f"{label}需为数字，不能是布尔值")
    try:
        num = float(value)
    except (TypeError, ValueError) as exc:
        raise RiaValidationError(f"{label}需为数字，收到：{value!r}") from exc
    if not math.isfinite(num):
        raise RiaValidationError(f"{label}需为有限数字，收到：{value!r}")
    if min_value is not None and num < min_value:
        raise RiaValidationError(f"{label}需 ≥ {min_value:g}，收到：{num:g}")
    if max_value is not None and num > max_value:
        raise RiaValidationError(f"{label}需 ≤ {max_value:g}，收到：{num:g}")
    return num


class PlanService:
    """SQLite 方案库：plans / versions / confirmations。

    默认数据库路径取环境变量 RIA_DB_PATH（缺省 data/ria.db）；测试必须传 tmp_path。
    """

    def __init__(self, db_path: str | Path | None = None) -> None:
        self.db_path = schema.resolve_db_path(db_path)
        schema.init_schema(self.db_path)

    # ---- 方案 ----
    def create_plan(
        self, name: str, *, category: str = "", brand: str = "", notes: str = ""
    ) -> str:
        """创建方案，返回 plan_id。"""
        clean_name = str(name or "").strip()
        if not clean_name:
            raise RiaValidationError("方案名称不能为空")
        plan_id = _new_id("plan")
        now = now_iso()
        with schema.session(self.db_path, immediate=True) as conn:
            conn.execute(
                """
                INSERT INTO plans (plan_id, name, category, brand, notes, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    plan_id,
                    clean_name,
                    str(category or ""),
                    str(brand or ""),
                    str(notes or ""),
                    now,
                    now,
                ),
            )
        return plan_id

    def list_plans(self) -> list[dict[str, Any]]:
        """列出全部方案（按创建顺序），每项含 version_count。"""
        with schema.session(self.db_path) as conn:
            rows = conn.execute(
                _PLAN_SELECT + " ORDER BY p.created_at ASC, p.rowid ASC"
            ).fetchall()
        return [_row_to_plan(row) for row in rows]

    def get_plan(self, plan_id: str) -> Optional[dict[str, Any]]:
        """按 plan_id 取方案；不存在返回 None。"""
        with schema.session(self.db_path) as conn:
            row = conn.execute(_PLAN_SELECT + " WHERE p.plan_id = ?", (plan_id,)).fetchone()
        return _row_to_plan(row) if row is not None else None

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
        profile_obj = _normalize_profile(profile)
        site_obj = _parse_object(site, SiteSpec, "点位")
        candidate_list = _parse_list(candidate_sites, SiteSpec, "候选点位")
        snapshot_obj = _parse_object(snapshot, SiteSnapshot, "点位快照")
        params_obj = _parse_object(params, CostParams, "成本参数")
        assumption_list = _parse_list(assumptions, Assumption, "假设")
        revenue_obj = _parse_object(revenue, RevenueEstimate, "营收预估")
        calc_obj = _parse_object(calc, CalcResult, "测算结果")
        extra_dict = _normalize_extra(extra)
        confirmation_list = _normalize_confirmations(confirmations)
        parent_id = str(parent_version_id).strip() if parent_version_id else None

        with schema.session(self.db_path, immediate=True) as conn:
            plan_row = conn.execute(
                "SELECT plan_id FROM plans WHERE plan_id = ?", (plan_id,)
            ).fetchone()
            if plan_row is None:
                raise RiaNotFoundError(f"方案不存在：{plan_id}")
            if parent_id is not None:
                parent_row = conn.execute(
                    "SELECT plan_id FROM versions WHERE version_id = ?", (parent_id,)
                ).fetchone()
                if parent_row is None:
                    raise RiaNotFoundError(f"父版本不存在：{parent_id}")
                if parent_row["plan_id"] != plan_id:
                    raise RiaValidationError(
                        f"父版本 {parent_id} 不属于方案 {plan_id}，不能作为父版本"
                    )
            version_no = _next_version_no(conn, plan_id)
            version_id = _new_id("ver")
            created_at = now_iso()
            status = STATUS_CONFIRMED if confirmed else STATUS_DRAFT
            bound = _bind_confirmations(confirmation_list, version_id, created_at)
            if confirmed:
                bound.append(
                    _status_confirmation(
                        version_id,
                        STATUS_DRAFT,
                        STATUS_CONFIRMED,
                        created_at,
                        action="confirm",
                        note="保存版本时确认",
                    )
                )
            version = PlanVersion(
                version_id=version_id,
                plan_id=plan_id,
                version_no=version_no,
                label=str(label or ""),
                parent_version_id=parent_id,
                status=status,
                profile=profile_obj,
                site=site_obj,
                candidate_sites=candidate_list,
                snapshot=snapshot_obj,
                params=params_obj,
                assumptions=assumption_list,
                revenue=revenue_obj,
                calc=calc_obj,
                confirmations=bound,
                created_at=created_at,
                applied_at=None,
                notes=str(notes or ""),
                extra=extra_dict,
            )
            _insert_version_row(conn, version)
            _insert_confirmation_rows(conn, plan_id, bound)
            _touch_plan(conn, plan_id, created_at)
        return version

    def list_versions(self, plan_id: str) -> list[PlanVersion]:
        """按 version_no 升序列出方案的全部版本；方案不存在抛 RiaNotFoundError。"""
        with schema.session(self.db_path) as conn:
            plan_row = conn.execute(
                "SELECT plan_id FROM plans WHERE plan_id = ?", (plan_id,)
            ).fetchone()
            if plan_row is None:
                raise RiaNotFoundError(f"方案不存在：{plan_id}")
            rows = conn.execute(
                "SELECT * FROM versions WHERE plan_id = ? ORDER BY version_no ASC",
                (plan_id,),
            ).fetchall()
        return [_row_to_version(row) for row in rows]

    def get_version(self, version_id: str) -> Optional[PlanVersion]:
        """按 version_id 取版本；不存在返回 None。"""
        with schema.session(self.db_path) as conn:
            row = conn.execute(
                "SELECT * FROM versions WHERE version_id = ?", (version_id,)
            ).fetchone()
        return _row_to_version(row) if row is not None else None

    def confirm_version(
        self,
        version_id: str,
        confirmations: Optional[Sequence[Confirmation | Mapping[str, Any]]] = None,
    ) -> PlanVersion:
        """把 draft 版本标记为 confirmed，并记录确认审计。"""
        extra_confs = _normalize_confirmations(confirmations)
        with schema.session(self.db_path, immediate=True) as conn:
            row = conn.execute(
                "SELECT * FROM versions WHERE version_id = ?", (version_id,)
            ).fetchone()
            if row is None:
                raise RiaNotFoundError(f"版本不存在：{version_id}")
            version = _row_to_version(row)
            if version.status == STATUS_APPLIED:
                raise RiaValidationError(
                    f"版本 {version_id} 已应用（applied），不能再修改确认状态"
                )
            now = now_iso()
            new_confs = _bind_confirmations(extra_confs, version.version_id, now)
            new_status = version.status
            if version.status == STATUS_DRAFT:
                new_status = STATUS_CONFIRMED
                new_confs.append(
                    _status_confirmation(
                        version.version_id,
                        STATUS_DRAFT,
                        STATUS_CONFIRMED,
                        now,
                        action="confirm",
                        note="确认版本",
                    )
                )
            if new_confs or new_status != version.status:
                all_confs = [*version.confirmations, *new_confs]
                conn.execute(
                    "UPDATE versions SET status = ?, confirmations_json = ? WHERE version_id = ?",
                    (new_status, schema.dumps(all_confs), version_id),
                )
                _insert_confirmation_rows(conn, version.plan_id, new_confs)
                _touch_plan(conn, version.plan_id, now)
            updated = conn.execute(
                "SELECT * FROM versions WHERE version_id = ?", (version_id,)
            ).fetchone()
        return _row_to_version(updated)

    # ---- 对比 / 回退 / 应用 ----
    def compare(
        self, version_ids: Sequence[str], *, baseline: Optional[str] = None
    ) -> ComparisonResult:
        """对比多个已保存版本（可跨方案）；缺失 version_id 抛 RiaNotFoundError。"""
        ids = [str(vid) for vid in (version_ids or [])]
        if len(ids) < 2:
            raise RiaValidationError("对比至少需要两个版本（或两个方案的版本）")
        entries: list[tuple[PlanVersion, str]] = []
        with schema.session(self.db_path) as conn:
            for version_id in ids:
                row = conn.execute(
                    "SELECT * FROM versions WHERE version_id = ?", (version_id,)
                ).fetchone()
                if row is None:
                    raise RiaNotFoundError(f"版本不存在：{version_id}")
                version = _row_to_version(row)
                plan_row = conn.execute(
                    "SELECT name FROM plans WHERE plan_id = ?", (version.plan_id,)
                ).fetchone()
                plan_name = plan_row["name"] if plan_row is not None else ""
                entries.append((version, plan_name))
        return build_comparison(entries, baseline_version_id=baseline)

    def rollback(
        self,
        plan_id: str,
        version_id: str,
        *,
        reason: str = "",
        confirmed: bool = False,
    ) -> PlanVersion:
        """复制指定旧版本内容生成新版本（永不删除/改写历史）。"""
        reason_text = str(reason or "").strip()
        with schema.session(self.db_path, immediate=True) as conn:
            plan_row = conn.execute(
                "SELECT plan_id FROM plans WHERE plan_id = ?", (plan_id,)
            ).fetchone()
            if plan_row is None:
                raise RiaNotFoundError(f"方案不存在：{plan_id}")
            row = conn.execute(
                "SELECT * FROM versions WHERE version_id = ?", (version_id,)
            ).fetchone()
            if row is None:
                raise RiaNotFoundError(f"版本不存在：{version_id}")
            source = _row_to_version(row)
            if source.plan_id != plan_id:
                raise RiaValidationError(
                    f"版本 {version_id} 不属于方案 {plan_id}，无法回退"
                )
            version_no = _next_version_no(conn, plan_id)
            new_version_id = _new_id("ver")
            created_at = now_iso()
            status = STATUS_CONFIRMED if confirmed else STATUS_DRAFT
            confirmations: list[Confirmation] = []
            if confirmed:
                note = f"回退自 {source.display_name}（{source.version_id}）并确认"
                if reason_text:
                    note = f"{note}：{reason_text}"
                confirmations.append(
                    _status_confirmation(
                        new_version_id,
                        STATUS_DRAFT,
                        STATUS_CONFIRMED,
                        created_at,
                        action="confirm",
                        note=note,
                    )
                )
            version = PlanVersion(
                version_id=new_version_id,
                plan_id=plan_id,
                version_no=version_no,
                label=f"{source.display_name}（回退）",
                parent_version_id=source.version_id,
                status=status,
                profile=source.profile,
                site=source.site,
                candidate_sites=list(source.candidate_sites),
                snapshot=source.snapshot,
                params=source.params,
                assumptions=list(source.assumptions),
                revenue=source.revenue,
                calc=source.calc,
                confirmations=confirmations,
                created_at=created_at,
                applied_at=None,
                notes=reason_text or source.notes,
                extra=dict(source.extra),
            )
            _insert_version_row(conn, version)
            _insert_confirmation_rows(conn, plan_id, confirmations)
            _touch_plan(conn, plan_id, created_at)
            new_row = conn.execute(
                "SELECT * FROM versions WHERE version_id = ?", (new_version_id,)
            ).fetchone()
        return _row_to_version(new_row)

    def apply_version(
        self,
        version_id: str,
        confirmation: Optional[Confirmation | Mapping[str, Any]] = None,
    ) -> PlanVersion:
        """仅接受已确认版本；未确认抛 RiaValidationError；成功写入确认审计。"""
        provided_list = _normalize_confirmations([confirmation]) if confirmation is not None else []
        with schema.session(self.db_path, immediate=True) as conn:
            row = conn.execute(
                "SELECT * FROM versions WHERE version_id = ?", (version_id,)
            ).fetchone()
            if row is None:
                raise RiaNotFoundError(f"版本不存在：{version_id}")
            version = _row_to_version(row)
            if version.status not in (STATUS_CONFIRMED, STATUS_APPLIED):
                raise RiaValidationError(
                    f"版本 {version_id} 尚未确认（当前状态：{version.status}），"
                    "请先确认版本后再应用"
                )
            now = now_iso()
            if not provided_list:
                audit = _status_confirmation(
                    version.version_id,
                    version.status,
                    STATUS_APPLIED,
                    now,
                    action="apply",
                    note="应用版本",
                )
            else:
                provided = provided_list[0]
                audit = Confirmation(
                    field_id=provided.field_id,
                    action="apply",
                    timestamp=provided.timestamp or now,
                    version_id=version.version_id,
                    old_value=(
                        provided.old_value if provided.old_value is not None else version.status
                    ),
                    new_value=(
                        provided.new_value if provided.new_value is not None else STATUS_APPLIED
                    ),
                    actor=provided.actor or "user",
                    note=provided.note or "应用版本",
                )
            all_confs = [*version.confirmations, audit]
            conn.execute(
                "UPDATE versions SET status = ?, applied_at = ?, confirmations_json = ? "
                "WHERE version_id = ?",
                (STATUS_APPLIED, now, schema.dumps(all_confs), version_id),
            )
            _insert_confirmation_rows(conn, version.plan_id, [audit])
            _touch_plan(conn, version.plan_id, now)
            updated = conn.execute(
                "SELECT * FROM versions WHERE version_id = ?", (version_id,)
            ).fetchone()
        return _row_to_version(updated)

    def list_confirmations(self, version_id: Optional[str] = None) -> list[Confirmation]:
        """列出确认审计（按发生顺序）；传 version_id 时只看该版本。"""
        with schema.session(self.db_path) as conn:
            if version_id is None:
                rows = conn.execute("SELECT * FROM confirmations ORDER BY id ASC").fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM confirmations WHERE version_id = ? ORDER BY id ASC",
                    (version_id,),
                ).fetchall()
        return [_row_to_confirmation(row) for row in rows]

    # ---- 投后实绩（P2-3：仅存储与校验，不重算财务公式、不 import revenue/report/calc） ----
    def record_actual(
        self,
        *,
        plan_id: str,
        version_id: str,
        month: str,
        actual_daily_customers: Any,
        actual_aov: Any,
        actual_monthly_revenue: Any,
        actual_monthly_total_cost: Any,
        actual_monthly_net_profit: Any,
        operating_days: Any = 30.0,
        actual_delivery_share: Any = None,
        actual_material_cost: Any = None,
        actual_fixed_cost: Any = None,
        notes: str = "",
        extra: Optional[Mapping[str, Any]] = None,
        actual_id: Optional[str] = None,
        replace: bool = False,
    ) -> dict[str, Any]:
        """录入某版本某月的投后实绩；同 (version_id, month) 默认拒绝，replace=True 受控更新。"""
        pid = str(plan_id or "").strip()
        vid = str(version_id or "").strip()
        if not pid:
            raise RiaValidationError("plan_id 不能为空")
        if not vid:
            raise RiaValidationError("version_id 不能为空")
        month_key = _validate_actual_month(month)
        days = _actual_number(operating_days, "operating_days", required=True, min_value=1e-6)
        customers = _actual_number(
            actual_daily_customers, "actual_daily_customers", required=True, min_value=0.0
        )
        aov = _actual_number(actual_aov, "actual_aov", required=True, min_value=0.0)
        revenue = _actual_number(
            actual_monthly_revenue, "actual_monthly_revenue", required=True, min_value=0.0
        )
        total_cost = _actual_number(
            actual_monthly_total_cost, "actual_monthly_total_cost", required=True, min_value=0.0
        )
        net_profit = _actual_number(
            actual_monthly_net_profit, "actual_monthly_net_profit", required=True
        )
        delivery_share = _actual_number(
            actual_delivery_share,
            "actual_delivery_share",
            required=False,
            allow_none=True,
            min_value=0.0,
            max_value=1.0,
        )
        material_cost = _actual_number(
            actual_material_cost,
            "actual_material_cost",
            required=False,
            allow_none=True,
            min_value=0.0,
        )
        fixed_cost = _actual_number(
            actual_fixed_cost,
            "actual_fixed_cost",
            required=False,
            allow_none=True,
            min_value=0.0,
        )
        if extra is not None and not isinstance(extra, MappingABC):
            raise RiaValidationError("实绩附加信息（extra）必须是字典")
        extra_dict = dict(extra or {})
        aid = str(actual_id or "").strip() or _new_id("act")
        created_at = now_iso()
        with schema.session(self.db_path, immediate=True) as conn:
            plan_row = conn.execute(
                "SELECT plan_id FROM plans WHERE plan_id = ?", (pid,)
            ).fetchone()
            if plan_row is None:
                raise RiaNotFoundError(f"方案不存在：{pid}")
            ver_row = conn.execute(
                "SELECT plan_id FROM versions WHERE version_id = ?", (vid,)
            ).fetchone()
            if ver_row is None:
                raise RiaNotFoundError(f"版本不存在：{vid}")
            if ver_row["plan_id"] != pid:
                raise RiaValidationError(f"版本 {vid} 不属于方案 {pid}，无法录入实绩")
            existing = conn.execute(
                "SELECT * FROM store_actuals WHERE version_id = ? AND month = ?",
                (vid, month_key),
            ).fetchone()
            if existing is not None:
                if not replace:
                    raise RiaValidationError(
                        f"该版本 {vid} 在 {month_key} 已录入实绩（actual_id={existing['actual_id']}）；"
                        "如需修改请先删除或显式传 replace=True 受控更新"
                    )
                conn.execute(
                    """
                    UPDATE store_actuals
                       SET operating_days = ?, actual_daily_customers = ?, actual_aov = ?,
                           actual_monthly_revenue = ?, actual_delivery_share = ?,
                           actual_material_cost = ?, actual_fixed_cost = ?,
                           actual_monthly_total_cost = ?, actual_monthly_net_profit = ?,
                           notes = ?, extra_json = ?
                     WHERE actual_id = ?
                    """,
                    (
                        days,
                        customers,
                        aov,
                        revenue,
                        delivery_share,
                        material_cost,
                        fixed_cost,
                        total_cost,
                        net_profit,
                        str(notes or ""),
                        schema.dumps(extra_dict),
                        existing["actual_id"],
                    ),
                )
                row = conn.execute(
                    "SELECT * FROM store_actuals WHERE actual_id = ?",
                    (existing["actual_id"],),
                ).fetchone()
                _touch_plan(conn, pid, created_at)
                return _row_to_actual(row)
            dup_id = conn.execute(
                "SELECT actual_id FROM store_actuals WHERE actual_id = ?", (aid,)
            ).fetchone()
            if dup_id is not None:
                raise RiaValidationError(f"实绩记录 ID 已存在：{aid}")
            conn.execute(
                """
                INSERT INTO store_actuals (
                    actual_id, plan_id, version_id, month, operating_days,
                    actual_daily_customers, actual_aov, actual_monthly_revenue,
                    actual_delivery_share, actual_material_cost, actual_fixed_cost,
                    actual_monthly_total_cost, actual_monthly_net_profit,
                    notes, created_at, extra_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    aid,
                    pid,
                    vid,
                    month_key,
                    days,
                    customers,
                    aov,
                    revenue,
                    delivery_share,
                    material_cost,
                    fixed_cost,
                    total_cost,
                    net_profit,
                    str(notes or ""),
                    created_at,
                    schema.dumps(extra_dict),
                ),
            )
            _touch_plan(conn, pid, created_at)
            row = conn.execute(
                "SELECT * FROM store_actuals WHERE actual_id = ?", (aid,)
            ).fetchone()
        return _row_to_actual(row)

    def list_actuals(
        self,
        plan_id: Optional[str] = None,
        version_id: Optional[str] = None,
    ) -> list[dict[str, Any]]:
        """列出投后实绩（可按 plan_id / version_id 过滤；按月份升序稳定排序）。"""
        clauses: list[str] = []
        args: list[Any] = []
        if plan_id is not None:
            pid = str(plan_id).strip()
            if not pid:
                raise RiaValidationError("plan_id 不能为空字符串")
            clauses.append("plan_id = ?")
            args.append(pid)
        if version_id is not None:
            vid = str(version_id).strip()
            if not vid:
                raise RiaValidationError("version_id 不能为空字符串")
            clauses.append("version_id = ?")
            args.append(vid)
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        sql = (
            "SELECT * FROM store_actuals"
            + where
            + " ORDER BY month ASC, created_at ASC, actual_id ASC"
        )
        with schema.session(self.db_path) as conn:
            rows = conn.execute(sql, tuple(args)).fetchall()
        return [_row_to_actual(row) for row in rows]

    def delete_actual(self, actual_id: str) -> bool:
        """删除一条实绩记录；不存在抛 RiaNotFoundError。"""
        aid = str(actual_id or "").strip()
        if not aid:
            raise RiaValidationError("actual_id 不能为空")
        with schema.session(self.db_path, immediate=True) as conn:
            row = conn.execute(
                "SELECT actual_id, plan_id FROM store_actuals WHERE actual_id = ?", (aid,)
            ).fetchone()
            if row is None:
                raise RiaNotFoundError(f"实绩记录不存在：{aid}")
            conn.execute("DELETE FROM store_actuals WHERE actual_id = ?", (aid,))
            _touch_plan(conn, row["plan_id"], now_iso())
        return True
