from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Optional
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.config import Settings
from app.connectors.aggregator import collect_academic_candidates, merge_and_deduplicate_candidates
from app.connectors.base import CandidateArticle
from app.models import ArticleSummary, SentArticle, Subscription, WeeklyDigest, utcnow
from app.services.email_service import EmailService
from app.services.gemini_curator import GeminiCuratorService
from app.utils.normalization import normalize_title

logger = logging.getLogger(__name__)

# A digest left in "generating" longer than this is considered abandoned (process crash/restart).
STALE_GENERATING_AFTER = timedelta(minutes=30)


class CurationInProgressError(RuntimeError):
    """Raised when another curation run for the same subscription is still generating."""


def _clip(value: Optional[str], max_len: int) -> Optional[str]:
    if value is None:
        return None
    return value if len(value) <= max_len else value[: max_len - 1].rstrip() + "…"


def _as_aware(dt: datetime) -> datetime:
    # SQLite returns naive datetimes even for DateTime(timezone=True) columns.
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def has_active_generation(db: Session, subscription_id: int, now: Optional[datetime] = None) -> bool:
    now = now or utcnow()
    rows = db.scalars(
        select(WeeklyDigest.created_at).where(
            WeeklyDigest.subscription_id == subscription_id,
            WeeklyDigest.status == "generating",
        )
    ).all()
    return any(now - _as_aware(created) < STALE_GENERATING_AFTER for created in rows)


def current_iso_week_key(tz_name: str, now_utc: Optional[datetime] = None) -> str:
    now = now_utc or utcnow()
    local_dt = now.astimezone(ZoneInfo(tz_name))
    iso_year, iso_week, _ = local_dt.isocalendar()
    return f"{iso_year}-W{iso_week:02d}"


def next_manual_week_key(db: Session, subscription_id: int, base_week_key: str) -> str:
    existing_keys = set(
        db.scalars(
            select(WeeklyDigest.week_key).where(
                WeeklyDigest.subscription_id == subscription_id,
                WeeklyDigest.week_key.like(f"{base_week_key}%"),
            )
        ).all()
    )
    # Manual runs never take the plain weekly key: that slot belongs to the scheduled
    # edition, which must still be generated and e-mailed at the user's chosen time.
    idx = 1
    while True:
        candidate = f"{base_week_key}-manual-{idx:02d}"
        if candidate not in existing_keys:
            return candidate
        idx += 1


class CurationPipeline:
    """
    Idempotent weekly scientific curation pipeline:
      1. Discover recent papers from academic APIs (OpenAlex, Europe PMC, PubMed, arXiv, Semantic Scholar, SciELO).
      2. Verify DOIs/metadata via Crossref and filter out already-sent hashes.
      3. Synthesize structured analyses via Gemini Structured Outputs.
      4. Anchor every final ArticleSummary to verified metadata (zero hallucinated DOIs/authors).
      5. Persist WeeklyDigest + ArticleSummary + SentArticle transactionally.
      6. Dispatch email immediately (manual run) or mark pending for scheduled local-time delivery.
    """

    def __init__(
        self,
        *,
        settings: Settings,
        gemini_service: Optional[GeminiCuratorService] = None,
        email_service: Optional[EmailService] = None,
    ) -> None:
        self.settings = settings
        self.gemini = gemini_service or GeminiCuratorService(settings)
        self.email_service = email_service or EmailService(settings)

    async def run_for_subscription(
        self,
        db: Session,
        subscription: Subscription,
        *,
        week_key: Optional[str] = None,
        is_manual: bool = False,
        send_email_now: bool = False,
        pre_fetched_candidates: Optional[list[CandidateArticle]] = None,
    ) -> tuple[WeeklyDigest, bool, str]:
        digest, already_existed = self.reserve_digest(
            db, subscription, week_key=week_key, is_manual=is_manual
        )
        if already_existed:
            return digest, False, "Digest semanal já gerado anteriormente."
        return await self.execute_digest(
            db,
            subscription,
            digest,
            send_email_now=send_email_now,
            pre_fetched_candidates=pre_fetched_candidates,
        )

    def reserve_digest(
        self,
        db: Session,
        subscription: Subscription,
        *,
        week_key: Optional[str] = None,
        is_manual: bool = False,
    ) -> tuple[WeeklyDigest, bool]:
        """
        Create the WeeklyDigest row in "generating" state (or return the existing weekly one).
        Returns (digest, already_existed). Fast and synchronous, so the API can reserve the
        edition, answer immediately and run the slow part in the background.
        """
        now = utcnow()
        base_week = week_key or current_iso_week_key(subscription.timezone, now)

        if is_manual and has_active_generation(db, subscription.id, now):
            raise CurationInProgressError(
                "Já existe uma curadoria em andamento para esta assinatura; aguarde a conclusão."
            )

        if is_manual:
            resolved_week_key = next_manual_week_key(db, subscription.id, base_week)
        else:
            resolved_week_key = base_week
            existing = db.scalar(
                select(WeeklyDigest)
                .options(selectinload(WeeklyDigest.articles))
                .where(
                    WeeklyDigest.subscription_id == subscription.id,
                    WeeklyDigest.week_key == resolved_week_key,
                )
            )
            if existing:
                logger.info(
                    "Idempotent skip: digest already exists for subscription=%s week=%s",
                    subscription.id,
                    resolved_week_key,
                )
                return existing, True

        period_end = now
        period_start = now - timedelta(days=subscription.lookback_days)

        digest: Optional[WeeklyDigest] = None
        for _attempt in range(3):
            digest = WeeklyDigest(
                subscription_id=subscription.id,
                week_key=resolved_week_key,
                is_manual=is_manual,
                period_start=period_start,
                period_end=period_end,
                status="generating",
                email_status="pending",
            )
            db.add(digest)
            try:
                db.commit()
                break
            except IntegrityError:
                # Concurrent run (double click / scheduler) grabbed the same week_key.
                db.rollback()
                digest = None
                if not is_manual:
                    existing = db.scalar(
                        select(WeeklyDigest)
                        .options(selectinload(WeeklyDigest.articles))
                        .where(
                            WeeklyDigest.subscription_id == subscription.id,
                            WeeklyDigest.week_key == resolved_week_key,
                        )
                    )
                    if existing:
                        return existing, True
                    break
                resolved_week_key = next_manual_week_key(db, subscription.id, base_week)
        if digest is None:
            raise CurationInProgressError("Não foi possível reservar a edição; tente novamente.")
        db.refresh(digest)
        return digest, False

    async def execute_digest(
        self,
        db: Session,
        subscription: Subscription,
        digest: WeeklyDigest,
        *,
        send_email_now: bool = False,
        pre_fetched_candidates: Optional[list[CandidateArticle]] = None,
    ) -> tuple[WeeklyDigest, bool, str]:
        """Discover, synthesize and persist a reserved digest; optionally e-mail it right away."""
        try:
            # 1. Load previously sent article hashes for weekly deduplication
            sent_rows = db.execute(
                select(SentArticle.article_hash, SentArticle.title).where(
                    SentArticle.subscription_id == subscription.id
                )
            ).all()
            sent_hashes = {row[0] for row in sent_rows}
            sent_titles = {t for t in (normalize_title(row[1]) for row in sent_rows) if t}

            # 2. Discover & verify candidates
            if pre_fetched_candidates is not None:
                raw_candidates = list(pre_fetched_candidates)
            else:
                english_topic = subscription.topic
                english_keywords = list(subscription.keywords)
                translate_fn = getattr(self.gemini, "translate_search_terms_to_english", None)
                if callable(translate_fn):
                    english_topic, english_keywords = await translate_fn(
                        topic=subscription.topic,
                        keywords=subscription.keywords,
                    )

                raw_candidates = await collect_academic_candidates(
                    topic=subscription.topic,
                    keywords=subscription.keywords,
                    sources=subscription.sources,
                    lookback_days=subscription.lookback_days,
                    max_articles=subscription.max_articles,
                    settings=self.settings,
                    english_topic=english_topic,
                    english_keywords=english_keywords,
                )

            deduped_candidates = merge_and_deduplicate_candidates(
                raw_candidates,
                exclude_hashes=sent_hashes,
                lookback_days=subscription.lookback_days,
                strict_verification=self.settings.strict_verification,
                exclude_titles=sent_titles,
            )

            if not deduped_candidates:
                digest.status = "empty"
                digest.executive_overview = (
                    "Nenhum artigo novo inédito foi encontrado na janela recente para este tópico. "
                    "O histórico de semanas anteriores continua disponível abaixo."
                )
                digest.article_count = 0
                digest.email_status = "skipped"
                db.commit()
                db.refresh(digest)
                return digest, False, "Nenhum artigo novo encontrado nesta execução."

            # 3. Synthesize structured summaries via Gemini
            synthesis = await self.gemini.synthesize_verified_digest(
                topic=subscription.topic,
                keywords=subscription.keywords,
                language=subscription.language,
                max_articles=subscription.max_articles,
                candidates=deduped_candidates,
            )

            # 4. Anchor each synthesized item strictly back to verified candidate metadata
            candidate_map = {c.candidate_id: c for c in deduped_candidates}
            used_hashes: set[str] = set()
            persisted_articles: list[ArticleSummary] = []

            for item in synthesis.selected_articles:
                cand = candidate_map.get(item.candidate_id)
                if not cand:
                    logger.warning("Ignoring unknown candidate_id=%r returned by LLM", item.candidate_id)
                    continue
                if cand.article_hash in used_hashes or cand.article_hash in sent_hashes:
                    continue
                used_hashes.add(cand.article_hash)

                # Respect column sizes: PostgreSQL rejects over-long strings and the
                # whole digest would fail (SQLite in tests silently accepts them).
                doi_value = cand.doi if cand.doi and len(cand.doi) <= 200 else None
                article_row = ArticleSummary(
                    digest_id=digest.id,
                    article_hash=cand.article_hash,
                    title=_clip(cand.title, 600),
                    authors=cand.authors,
                    journal=_clip(cand.journal, 300),
                    published_date=_clip(cand.published_date, 32),
                    doi=doi_value,
                    canonical_url=_clip(cand.canonical_url, 1000),
                    source_platform=cand.source_platform,
                    verification_status=cand.verification_status,
                    bibliographic_reference=item.bibliographic_reference or cand.format_fallback_citation(),
                    executive_summary=item.executive_summary,
                    problem_statement=item.problem_statement,
                    methodology=item.methodology,
                    key_findings=item.key_findings,
                    limitations_and_impact=item.limitations_and_impact,
                    relevance_to_topic=item.relevance_to_topic,
                    relevance_score=float(item.relevance_score),
                    grounding_urls=cand.grounding_urls,
                )
                db.add(article_row)
                persisted_articles.append(article_row)

                db.add(
                    SentArticle(
                        subscription_id=subscription.id,
                        digest_id=digest.id,
                        article_hash=cand.article_hash,
                        doi=doi_value,
                        canonical_url=_clip(cand.canonical_url, 1000),
                        title=_clip(cand.title, 600),
                    )
                )

                if len(persisted_articles) >= subscription.max_articles:
                    break

            digest.executive_overview = synthesis.executive_overview
            digest.article_count = len(persisted_articles)
            digest.status = "ready" if persisted_articles else "empty"
            synthesis_err = getattr(self.gemini, "last_synthesis_error", None)
            if synthesis_err:
                digest.error_message = f"Modo de contingência: {synthesis_err}"[:1000]
            if not persisted_articles:
                digest.email_status = "skipped"

            db.commit()

            # Reload digest with ordered articles
            digest = db.scalar(
                select(WeeklyDigest)
                .options(selectinload(WeeklyDigest.articles))
                .where(WeeklyDigest.id == digest.id)
            )

            # 5. Dispatch email if requested immediately
            if send_email_now and digest.status == "ready":
                sent, message = await self.dispatch_digest_email(db, subscription, digest)
                return digest, sent, message

            return digest, False, "Digest gerado e aguardando horário agendado de envio."

        except Exception as exc:
            logger.exception("Curation pipeline failed for subscription=%s: %s", subscription.id, exc)
            db.rollback()
            digest_ref = db.get(WeeklyDigest, digest.id)
            if digest_ref:
                digest_ref.status = "failed"
                # error_message is shown on the public digest page: keep internals in the logs only.
                digest_ref.error_message = (
                    f"Falha interna na curadoria ({type(exc).__name__}). Tente novamente mais tarde."
                )
                digest_ref.email_status = "skipped"
                db.commit()
                db.refresh(digest_ref)
                return digest_ref, False, "Erro na curadoria; os detalhes foram registrados no log do servidor."
            raise

    async def dispatch_digest_email(
        self,
        db: Session,
        subscription: Subscription,
        digest: WeeklyDigest,
    ) -> tuple[bool, str]:
        if digest.status != "ready" or digest.article_count == 0:
            digest.email_status = "skipped"
            db.commit()
            return False, "Digest sem novos artigos; e-mail ignorado."

        sent, message = await self.email_service.send_digest_email(
            subscription=subscription,
            digest=digest,
        )
        digest.email_attempts += 1
        if sent:
            digest.email_status = "sent"
            digest.email_sent_at = datetime.now(timezone.utc)
            digest.email_error = None
        else:
            digest.email_status = "failed" if self.settings.is_smtp_configured else "skipped"
            digest.email_error = message[:1000]
        db.commit()
        db.refresh(digest)
        return sent, message
