from __future__ import annotations

import secrets
import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from edudesk.core.security import generate_api_key, hash_api_key
from edudesk.modules.tenants.models import Tenant


@dataclass(frozen=True, slots=True)
class TenantContext:
    """Who is calling. Built only from verified credentials, then passed explicitly
    to every repository call. Agents and tools receive it too, never the raw id from text."""

    tenant_id: uuid.UUID
    slug: str


@dataclass(frozen=True, slots=True)
class TenantCredentials:
    tenant: Tenant
    api_key: str  # shown once at creation, never stored


def create_tenant(session: Session, *, slug: str, name: str) -> TenantCredentials:
    api_key = generate_api_key()
    tenant = Tenant(
        slug=slug,
        name=name,
        api_key_hash=hash_api_key(api_key),
        webhook_secret=secrets.token_urlsafe(32),
    )
    session.add(tenant)
    session.flush()
    return TenantCredentials(tenant=tenant, api_key=api_key)


def get_by_slug(session: Session, slug: str) -> Tenant | None:
    return session.scalar(select(Tenant).where(Tenant.slug == slug))


def authenticate_api_key(session: Session, api_key: str) -> TenantContext | None:
    tenant = session.scalar(
        select(Tenant).where(Tenant.api_key_hash == hash_api_key(api_key), Tenant.is_active)
    )
    if tenant is None:
        return None
    return TenantContext(tenant_id=tenant.id, slug=tenant.slug)
