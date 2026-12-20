"""FastAPI dependency that turns an API key into a TenantContext."""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Header, HTTPException, status
from sqlalchemy.orm import Session

from edudesk.core.db import get_db
from edudesk.modules.tenants.service import TenantContext, authenticate_api_key


def require_tenant(
    x_api_key: Annotated[str | None, Header()] = None,
    db: Session = Depends(get_db),
) -> TenantContext:
    if not x_api_key:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "missing X-API-Key")
    ctx = authenticate_api_key(db, x_api_key)
    if ctx is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid API key")
    return ctx


CurrentTenant = Annotated[TenantContext, Depends(require_tenant)]
