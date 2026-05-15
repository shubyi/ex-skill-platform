from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import get_current_admin, hash_password
from app.db.postgres import AsyncSessionLocal, get_db
from app.models import AuditLog, BillingAccount, Character, MemorySweepLog, ModerationEvent, User
from app.services.billing_service import BillingService
from app.services.llm_providers import get_registry
from app.services.memory_forget_service import MemoryForgetService
from app.services.runtime_settings import (
    EDITABLE_SETTINGS,
    effective_settings,
    load_overrides,
    reset_override,
    write_overrides,
)

router = APIRouter(prefix="/admin", tags=["admin"])


class AdminUserCreate(BaseModel):
    email: EmailStr
    password: str = Field(min_length=6, max_length=128)
    display_name: str | None = Field(default=None, max_length=120)
    role: str = Field(default="user", pattern="^(user|admin)$")
    plan: str = Field(default="free", max_length=32)
    initial_credits: int | None = Field(default=None, ge=0)


class AdminUserUpdate(BaseModel):
    display_name: str | None = Field(default=None, max_length=120)
    role: str | None = Field(default=None, pattern="^(user|admin)$")
    plan: str | None = Field(default=None, max_length=32)
    status: str | None = Field(default=None, pattern="^(active|disabled|deleted)$")
    password: str | None = Field(default=None, min_length=6, max_length=128)
    credits_delta: int | None = Field(default=None, description="positive topup, negative deduct")


def _serialize_user(user: User, account: BillingAccount | None) -> dict:
    return {
        "id": str(user.id),
        "email": user.email,
        "display_name": user.display_name,
        "status": user.status,
        "role": getattr(user, "role", "user"),
        "plan": user.plan,
        "credits_remaining": account.credits_remaining if account else 0,
        "credits_total": account.credits_total if account else 0,
        "created_at": user.created_at.isoformat() if user.created_at else None,
        "updated_at": user.updated_at.isoformat() if user.updated_at else None,
    }


async def _get_user_or_404(db: AsyncSession, user_id: UUID) -> User:
    user = await db.get(User, user_id)
    if not user:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "user not found")
    return user


@router.get("/users")
async def list_users(
    admin: Annotated[User, Depends(get_current_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
    q: str | None = Query(default=None, description="search by email or display_name"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
):
    stmt = select(User).order_by(User.created_at.desc())
    count_stmt = select(func.count(User.id))
    if q:
        like = f"%{q.lower()}%"
        cond = or_(func.lower(User.email).like(like), func.lower(User.display_name).like(like))
        stmt = stmt.where(cond)
        count_stmt = count_stmt.where(cond)
    stmt = stmt.limit(limit).offset(offset)
    users = (await db.execute(stmt)).scalars().all()
    total = (await db.execute(count_stmt)).scalar_one()

    accounts = {}
    if users:
        rows = await db.execute(
            select(BillingAccount).where(BillingAccount.user_id.in_([u.id for u in users]))
        )
        for acc in rows.scalars().all():
            accounts[acc.user_id] = acc

    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "items": [_serialize_user(u, accounts.get(u.id)) for u in users],
    }


@router.post("/users", status_code=status.HTTP_201_CREATED)
async def create_user(
    payload: AdminUserCreate,
    admin: Annotated[User, Depends(get_current_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    existing = await db.execute(select(User).where(User.email == payload.email))
    if existing.scalar_one_or_none():
        raise HTTPException(status.HTTP_409_CONFLICT, "email already registered")

    user = User(
        email=payload.email,
        password_hash=hash_password(payload.password),
        display_name=payload.display_name or payload.email.split("@")[0],
        role=payload.role,
        plan=payload.plan,
        status="active",
    )
    db.add(user)
    await db.flush()

    account = await BillingService(db).ensure_account(user)
    if payload.initial_credits is not None and payload.initial_credits != account.credits_remaining:
        delta = payload.initial_credits - account.credits_remaining
        if delta > 0:
            await BillingService(db).topup(user.id, delta, reason="admin initial grant")
        # ignore negative diff at creation; admin can adjust later

    db.add(
        AuditLog(
            user_id=admin.id,
            action="admin.user.create",
            meta={"target_user_id": str(user.id), "email": user.email, "role": user.role},
        )
    )
    await db.commit()
    await db.refresh(user)
    account = await BillingService(db).get_account(user.id)
    return _serialize_user(user, account)


@router.patch("/users/{user_id}")
async def update_user(
    user_id: UUID,
    payload: AdminUserUpdate,
    admin: Annotated[User, Depends(get_current_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    user = await _get_user_or_404(db, user_id)

    changes: dict = {}
    if payload.display_name is not None:
        user.display_name = payload.display_name
        changes["display_name"] = payload.display_name
    if payload.role is not None:
        if user.id == admin.id and payload.role != "admin":
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "cannot demote yourself")
        user.role = payload.role
        changes["role"] = payload.role
    if payload.plan is not None:
        user.plan = payload.plan
        changes["plan"] = payload.plan
    if payload.status is not None:
        if user.id == admin.id and payload.status != "active":
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "cannot disable yourself")
        user.status = payload.status
        changes["status"] = payload.status
    if payload.password is not None:
        user.password_hash = hash_password(payload.password)
        changes["password"] = "reset"

    if payload.credits_delta:
        billing = BillingService(db)
        if payload.credits_delta > 0:
            await billing.topup(user.id, payload.credits_delta, reason="admin adjust")
        else:
            account = await billing.get_account(user.id)
            if not account or account.credits_remaining + payload.credits_delta < 0:
                raise HTTPException(status.HTTP_400_BAD_REQUEST, "credits would go negative")
            await billing.consume(user.id, "admin_adjust", -payload.credits_delta, reason="admin adjust")
        changes["credits_delta"] = payload.credits_delta

    db.add(
        AuditLog(
            user_id=admin.id,
            action="admin.user.update",
            meta={"target_user_id": str(user.id), "changes": changes},
        )
    )
    await db.commit()
    await db.refresh(user)
    account = await BillingService(db).get_account(user.id)
    return _serialize_user(user, account)


@router.delete("/users/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def disable_user(
    user_id: UUID,
    admin: Annotated[User, Depends(get_current_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    user = await _get_user_or_404(db, user_id)
    if user.id == admin.id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "cannot disable yourself")
    user.status = "disabled"
    db.add(
        AuditLog(
            user_id=admin.id,
            action="admin.user.disable",
            meta={"target_user_id": str(user.id)},
        )
    )
    await db.commit()


class SettingsUpdate(BaseModel):
    updates: dict


@router.get("/providers")
async def list_providers(
    admin: Annotated[User, Depends(get_current_admin)],
):
    """Return known LLM providers and which ones have an API key configured."""
    return get_registry().list_available()


@router.get("/settings")
async def get_settings_overview(
    admin: Annotated[User, Depends(get_current_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    effective = await effective_settings(db)
    overrides = await load_overrides(db)
    items = []
    for spec in EDITABLE_SETTINGS:
        items.append(
            {
                "key": spec.key,
                "label": spec.label,
                "description": spec.description,
                "category": spec.category,
                "type": spec.type,
                "min": spec.min,
                "max": spec.max,
                "default": getattr(effective, spec.key)
                if spec.key not in overrides
                else None,
                "value": getattr(effective, spec.key),
                "overridden": spec.key in overrides,
            }
        )
    # When overridden, replace `default` with the env-baseline value so the UI
    # can show "× reset" alongside it.
    if overrides:
        from app.core.config import get_settings as _gs

        baseline = _gs()
        for it in items:
            if it["overridden"]:
                it["default"] = getattr(baseline, it["key"])
    return {"items": items}


@router.patch("/settings")
async def patch_settings(
    payload: SettingsUpdate,
    admin: Annotated[User, Depends(get_current_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    try:
        coerced = await write_overrides(db, payload.updates, updated_by=str(admin.id))
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
    db.add(
        AuditLog(
            user_id=admin.id,
            action="admin.settings.update",
            meta={"keys": list(coerced.keys())},
        )
    )
    await db.commit()
    return {"updated": list(coerced.keys())}


@router.delete("/settings/{key}", status_code=status.HTTP_204_NO_CONTENT)
async def reset_setting(
    key: str,
    admin: Annotated[User, Depends(get_current_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    try:
        await reset_override(db, key)
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
    db.add(
        AuditLog(
            user_id=admin.id,
            action="admin.settings.reset",
            meta={"key": key},
        )
    )
    await db.commit()


@router.get("/moderation-events")
async def moderation_events(
    admin: Annotated[User, Depends(get_current_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
    limit: int = 100,
):
    result = await db.execute(
        select(ModerationEvent).order_by(ModerationEvent.created_at.desc()).limit(limit)
    )
    return [
        {
            "id": str(m.id),
            "user_id": str(m.user_id) if m.user_id else None,
            "character_id": str(m.character_id) if m.character_id else None,
            "object_type": m.object_type,
            "object_id": str(m.object_id) if m.object_id else None,
            "risk_type": m.risk_type,
            "severity": m.severity,
            "decision": m.decision,
            "details": m.details,
            "created_at": m.created_at.isoformat() if m.created_at else None,
        }
        for m in result.scalars().all()
    ]


@router.post("/memory/archive-stale-sweep")
async def archive_stale_sweep(
    admin: Annotated[User, Depends(get_current_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
    dry_run: bool = False,
):
    """Walk every character with status='ready' and run the archive_stale
    sweep on each. Designed for periodic execution via cron / scheduled
    agent — idempotent, only flips active→archived rows.

    Returns aggregated counts plus per-character breakdown so the caller
    can verify the sweep actually ran across the fleet. Also writes one
    fleet-wide MemorySweepLog row so /admin/memory/sweep-history can
    chart "system health" over time without per-character noise.
    """
    result = await db.execute(
        select(Character.id, Character.display_name).where(Character.status == "ready")
    )
    characters = list(result.all())

    totals = {"events": 0, "preferences": 0, "relationships": 0, "entities": 0}
    per_char: list[dict] = []
    errors: list[dict] = []
    avg_collect = {
        "events": [], "preferences": [], "relationships": [], "entities": [],
    }

    # Use a fresh session per character so a single bad row doesn't poison
    # the rest of the sweep — and to keep memory bounded for big fleets.
    triggered_by = f"admin:{admin.id}" if admin else "system_cron"
    for cid, name in characters:
        try:
            async with AsyncSessionLocal() as session:
                # write_log=False — we write one fleet-wide log row at the
                # end instead of N per-character rows.
                stats = await MemoryForgetService(session).archive_stale(
                    str(cid), dry_run=dry_run, triggered_by=triggered_by, write_log=False
                )
            archived = {
                k: stats[k]["archived"]
                for k in ("events", "preferences", "relationships", "entities")
            }
            for k in avg_collect:
                v = stats[k].get("avg_effective_strength_active")
                if v is not None:
                    avg_collect[k].append(v)
            for k, v in archived.items():
                totals[k] += v
            per_char.append({"character_id": str(cid), "name": name, **archived})
        except Exception as exc:
            errors.append({"character_id": str(cid), "name": name, "error": str(exc)[:200]})

    fleet_avg = {
        k: (int(round(sum(vs) / len(vs))) if vs else None)
        for k, vs in avg_collect.items()
    }
    summary = {
        "dry_run": dry_run,
        "characters_scanned": len(characters),
        "totals": totals,
        "fleet_avg_effective_strength_active": fleet_avg,
        "errors": errors,
        "per_character": per_char,
    }

    # Persist a single sweep log row so we can chart "is the fleet
    # healthily forgetting?" over time. character_id=NULL marks fleet-wide.
    db.add(
        MemorySweepLog(
            character_id=None,
            triggered_by=triggered_by,
            dry_run=dry_run,
            stats=summary,
        )
    )
    await db.commit()

    return summary


@router.get("/memory/sweep-history")
async def memory_sweep_history(
    admin: Annotated[User, Depends(get_current_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
    character_id: str | None = None,
    limit: int = 50,
):
    """Read sweep audit log. character_id=None returns fleet-wide rows
    (admin sweep endpoint). Pass a UUID to filter to one character."""
    stmt = select(MemorySweepLog).order_by(MemorySweepLog.created_at.desc())
    if character_id is None:
        stmt = stmt.where(MemorySweepLog.character_id.is_(None))
    else:
        stmt = stmt.where(MemorySweepLog.character_id == UUID(character_id))
    stmt = stmt.limit(min(max(1, limit), 500))
    result = await db.execute(stmt)
    return {
        "items": [
            {
                "id": str(row.id),
                "character_id": str(row.character_id) if row.character_id else None,
                "triggered_by": row.triggered_by,
                "dry_run": row.dry_run,
                "stats": row.stats,
                "created_at": row.created_at.isoformat() if row.created_at else None,
            }
            for row in result.scalars().all()
        ]
    }


@router.get("/audit-logs")
async def audit_logs(
    admin: Annotated[User, Depends(get_current_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
    limit: int = 200,
):
    result = await db.execute(
        select(AuditLog).order_by(AuditLog.created_at.desc()).limit(limit)
    )
    return [
        {
            "id": str(a.id),
            "user_id": str(a.user_id) if a.user_id else None,
            "character_id": str(a.character_id) if a.character_id else None,
            "action": a.action,
            "ip_address": a.ip_address,
            "user_agent": a.user_agent,
            "metadata": a.meta or {},
            "created_at": a.created_at.isoformat() if a.created_at else None,
        }
        for a in result.scalars().all()
    ]
