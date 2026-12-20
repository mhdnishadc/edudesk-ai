"""Import every module's ORM models so `Base.metadata` is complete (Alembic, tests).

Modules own their tables; this registry is the only place that knows about all of them.
"""

from edudesk.core.db import Base
from edudesk.modules.evals.models import EvalCase, EvalResult
from edudesk.modules.knowledge.models import KbChunk, KbDocument
from edudesk.modules.tenants.models import Tenant
from edudesk.modules.tickets.models import AgentRun, Message, Ticket, ToolCall

__all__ = [
    "AgentRun",
    "Base",
    "EvalCase",
    "EvalResult",
    "KbChunk",
    "KbDocument",
    "Message",
    "Tenant",
    "Ticket",
    "ToolCall",
]
