"""Operator CLI: `edudesk tenant create`, `edudesk kb ingest`, `edudesk eval retrieval` ...

The CLI is trusted operator tooling, so it addresses tenants by slug. The HTTP API never
does that: it derives the tenant from credentials.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated

import typer
from sqlalchemy.orm import Session

from edudesk.core.config import get_settings
from edudesk.core.db import session_scope
from edudesk.core.logging import configure_logging
from edudesk.modules.evals.dataset import load_golden, sync_cases
from edudesk.modules.evals.retrieval import run_retrieval_eval
from edudesk.modules.knowledge.embeddings import build_embedder
from edudesk.modules.knowledge.ingestion import ingest_directory
from edudesk.modules.knowledge.search import SearchMode, hybrid_search
from edudesk.modules.tenants import service as tenants
from edudesk.modules.tenants.service import TenantContext

app = typer.Typer(no_args_is_help=True, add_completion=False)
tenant_app = typer.Typer(no_args_is_help=True)
kb_app = typer.Typer(no_args_is_help=True)
eval_app = typer.Typer(no_args_is_help=True)
app.add_typer(tenant_app, name="tenant", help="Manage tenants")
app.add_typer(kb_app, name="kb", help="Knowledge base")
app.add_typer(eval_app, name="eval", help="Evaluation suites")

DEFAULT_GOLDEN = Path("evals/golden/tickets.jsonl")


@app.callback()
def _setup() -> None:
    s = get_settings()
    configure_logging(s.log_level, s.log_json)


def _resolve_tenant(session: Session, slug: str) -> TenantContext:
    t = tenants.get_by_slug(session, slug)
    if t is None:
        typer.secho(f"tenant {slug!r} not found (run: edudesk tenant create)", fg="red")
        raise typer.Exit(1)
    return TenantContext(tenant_id=t.id, slug=t.slug)


@tenant_app.command("create")
def tenant_create(
    slug: Annotated[str, typer.Option()],
    name: Annotated[str, typer.Option()],
    if_not_exists: Annotated[bool, typer.Option("--if-not-exists")] = False,
) -> None:
    """Create a tenant and print its API key and webhook secret (shown once)."""
    with session_scope() as s:
        if tenants.get_by_slug(s, slug):
            if if_not_exists:
                typer.echo(f"tenant {slug!r} already exists")
                return
            typer.secho(f"tenant {slug!r} already exists", fg="red")
            raise typer.Exit(1)
        creds = tenants.create_tenant(s, slug=slug, name=name)
        typer.echo(
            json.dumps(
                {
                    "tenant_id": str(creds.tenant.id),
                    "slug": slug,
                    "api_key": creds.api_key,
                    "webhook_secret": creds.tenant.webhook_secret,
                },
                indent=2,
            )
        )


@kb_app.command("ingest")
def kb_ingest(
    tenant: Annotated[str, typer.Option(help="Tenant slug")],
    path: Annotated[Path, typer.Option(exists=True, file_okay=False)] = Path("data/kb"),
) -> None:
    """Ingest every markdown file under PATH (idempotent)."""
    settings = get_settings()
    embedder = build_embedder(settings)
    with session_scope() as s:
        ctx = _resolve_tenant(s, tenant)
        results = ingest_directory(
            s,
            ctx,
            path,
            embedder=embedder,
            max_tokens=settings.chunk_max_tokens,
            overlap_tokens=settings.chunk_overlap_tokens,
        )
    for r in results:
        typer.echo(f"{r.status.value:>9}  {r.chunks:>3} chunks  {r.source_uri}")
    typer.echo(f"{len(results)} documents, embedding model: {embedder.model_name}")


@kb_app.command("search")
def kb_search(
    query: str,
    tenant: Annotated[str, typer.Option()],
    k: int = 5,
    mode: SearchMode = SearchMode.HYBRID,
) -> None:
    settings = get_settings()
    with session_scope() as s:
        ctx = _resolve_tenant(s, tenant)
        hits = hybrid_search(
            s,
            ctx,
            query,
            embedder=build_embedder(settings),
            top_k=k,
            mode=mode,
            candidate_k=settings.search_candidate_k,
            rrf_k=settings.rrf_k,
        )
    for i, h in enumerate(hits, start=1):
        typer.secho(
            f"{i}. [{h.score:.4f} vec={h.vector_rank} fts={h.fts_rank}] {h.citation}", bold=True
        )
        typer.echo(f"   {h.content[:200].replace(chr(10), ' ')}...")


@eval_app.command("sync")
def eval_sync(
    tenant: Annotated[str, typer.Option()],
    golden: Path = DEFAULT_GOLDEN,
) -> None:
    """Validate the golden JSONL and upsert it into eval_cases."""
    cases = load_golden(golden)
    with session_scope() as s:
        n = sync_cases(s, _resolve_tenant(s, tenant), cases)
    typer.echo(f"synced {n} eval cases")


@eval_app.command("retrieval")
def eval_retrieval(
    tenant: Annotated[str, typer.Option()],
    golden: Path = DEFAULT_GOLDEN,
    k: int = 5,
    mode: Annotated[list[SearchMode] | None, typer.Option()] = None,
    min_hit_rate: Annotated[float, typer.Option(help="Fail (exit 1) below this")] = 0.0,
    report: Annotated[Path | None, typer.Option(help="Write a JSON report")] = None,
) -> None:
    """Score retrieval on the golden set. Compare modes with --mode vector --mode fts ..."""
    settings = get_settings()
    embedder = build_embedder(settings)
    cases = load_golden(golden)
    modes = mode or [SearchMode.HYBRID]
    summaries = []
    with session_scope() as s:
        ctx = _resolve_tenant(s, tenant)
        sync_cases(s, ctx, cases)
        for m in modes:
            r = run_retrieval_eval(
                s,
                ctx,
                cases,
                embedder=embedder,
                k=k,
                mode=m,
                candidate_k=settings.search_candidate_k,
                rrf_k=settings.rrf_k,
            )
            summaries.append(r.summary() | {"embedding_model": embedder.model_name})
    for sm in summaries:
        typer.echo(
            f"{sm['mode']:>7}  hit@{k}={sm['hit_at_k']:.3f}  recall@{k}={sm['recall_at_k']:.3f}"
            f"  MRR={sm['mrr']:.3f}  (n={sm['cases']})"
        )
    if report:
        report.parent.mkdir(parents=True, exist_ok=True)
        report.write_text(json.dumps(summaries, indent=2), encoding="utf-8")
    primary = summaries[0]
    if float(primary["hit_at_k"]) < min_hit_rate:  # type: ignore[arg-type]
        typer.secho(f"hit@{k} below threshold {min_hit_rate}", fg="red")
        raise typer.Exit(1)


if __name__ == "__main__":
    app()
