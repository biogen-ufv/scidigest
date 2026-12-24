from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.database import get_db
from app.models import SentArticle, Subscription, WeeklyDigest
from app.schemas import (
    ArticleSummaryResponse,
    DigestPageResponse,
    PublicSubscriptionInfo,
    WeeklyDigestDetailResponse,
    WeeklyDigestSummaryItem,
)

router = APIRouter(prefix="/api/digests", tags=["digests"])


@router.get("/{access_token}", response_model=DigestPageResponse)
def get_digest_page(
    access_token: str,
    week: Optional[str] = Query(default=None, description="Chave da semana (ex.: 2026-W50)"),
    source: Optional[str] = Query(
        default=None,
        description="Filtrar por fonte (openalex, europepmc, pubmed, arxiv, semantic_scholar, scielo)",
    ),
    verification: Optional[str] = Query(default=None, description="Filtrar por verificação (verified_doi, etc.)"),
    q: Optional[str] = Query(default=None, description="Busca textual em título, resumo ou periódico"),
    db: Session = Depends(get_db),
) -> DigestPageResponse:
    sub = db.scalar(select(Subscription).where(Subscription.access_token == access_token))
    if not sub:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Página de digest não encontrada.",
        )

    digests = db.scalars(
        select(WeeklyDigest)
        .where(WeeklyDigest.subscription_id == sub.id)
        .order_by(WeeklyDigest.created_at.desc())
    ).all()

    available_weeks = [WeeklyDigestSummaryItem.model_validate(d) for d in digests]
    total_sent = db.scalar(
        select(func.count(SentArticle.id)).where(SentArticle.subscription_id == sub.id)
    ) or 0

    selected_digest_row: Optional[WeeklyDigest] = None
    if digests:
        target_id = digests[0].id
        if week:
            matched = next((d for d in digests if d.week_key == week), None)
            if not matched:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"Edição '{week}' não encontrada para esta assinatura.",
                )
            target_id = matched.id

        selected_digest_row = db.scalar(
            select(WeeklyDigest)
            .options(selectinload(WeeklyDigest.articles))
            .where(WeeklyDigest.id == target_id)
        )

    selected_payload: Optional[WeeklyDigestDetailResponse] = None
    if selected_digest_row:
        articles = list(selected_digest_row.articles)
        if source:
            src_lower = source.strip().lower()
            articles = [a for a in articles if a.source_platform.lower() == src_lower]
        if verification:
            ver_lower = verification.strip().lower()
            articles = [a for a in articles if a.verification_status.lower() == ver_lower]
        if q:
            needle = q.strip().lower()
            articles = [
                a
                for a in articles
                if needle in a.title.lower()
                or needle in a.executive_summary.lower()
                or needle in (a.journal or "").lower()
                or needle in a.bibliographic_reference.lower()
            ]

        base = WeeklyDigestSummaryItem.model_validate(selected_digest_row)
        selected_payload = WeeklyDigestDetailResponse(
            **base.model_dump(),
            executive_overview=selected_digest_row.executive_overview,
            error_message=selected_digest_row.error_message,
            articles=[ArticleSummaryResponse.model_validate(a) for a in articles],
        )

    return DigestPageResponse(
        subscription=PublicSubscriptionInfo.model_validate(sub),
        available_weeks=available_weeks,
        selected_digest=selected_payload,
        total_sent_articles=total_sent,
    )
