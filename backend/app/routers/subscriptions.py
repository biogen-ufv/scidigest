from __future__ import annotations

import logging
from datetime import timedelta

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload, sessionmaker

from app.config import Settings, get_settings
from app.database import get_db, get_session_factory
from app.models import Subscription, WeeklyDigest, utcnow
from app.schemas import (
    SubscriptionCreate,
    SubscriptionResponse,
    SubscriptionUpdate,
    TestEmailResponse,
    TriggerCurationRequest,
    TriggerCurationResponse,
    WeeklyDigestDetailResponse,
)
from app.services.curation_pipeline import CurationInProgressError, CurationPipeline
from app.services.email_service import EmailService
from app.utils.rate_limit import SlidingWindowLimiter, client_ip, enforce

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/subscriptions", tags=["subscriptions"])

# In-process limiters (see app.utils.rate_limit for the single-worker caveat).
_settings_for_limits = get_settings()
signup_limiter = SlidingWindowLimiter(_settings_for_limits.subscribe_limit_per_ip_per_hour, 3600)
welcome_limiter = SlidingWindowLimiter(_settings_for_limits.welcome_emails_per_address_per_day, 86400)
test_email_limiter = SlidingWindowLimiter(_settings_for_limits.test_emails_per_subscription_per_hour, 3600)


def reset_rate_limiters() -> None:
    for limiter in (signup_limiter, welcome_limiter, test_email_limiter):
        limiter.reset()


def _to_subscription_response(sub: Subscription, settings: Settings) -> SubscriptionResponse:
    data = SubscriptionResponse.model_validate(sub)
    data.digest_url = f"{settings.app_base_url}/digest/{sub.access_token}"
    data.manage_url = f"{settings.app_base_url}/manage/{sub.manage_token}"
    return data


def _to_pending_confirmation_response(sub: Subscription) -> SubscriptionResponse:
    """Signup response under double opt-in: the tokens only travel by e-mail to the address owner."""
    data = SubscriptionResponse.model_validate(sub)
    data.access_token = ""
    data.manage_token = ""
    data.confirmation_required = True
    return data


def _get_subscription_by_manage_token(db: Session, manage_token: str) -> Subscription:
    sub = db.scalar(select(Subscription).where(Subscription.manage_token == manage_token))
    if not sub:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Assinatura não encontrada para o token informado.",
        )
    return sub


def _require_confirmed(sub: Subscription) -> None:
    if not sub.is_confirmed:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Confirme a assinatura antes de executar curadorias ou enviar e-mails.",
        )


async def _send_signup_email_background(
    subscription_id: int,
    settings: Settings,
    session_factory: sessionmaker,
    confirmation: bool,
) -> None:
    db = session_factory()
    try:
        sub = db.get(Subscription, subscription_id)
        if sub and settings.is_smtp_configured:
            email_service = EmailService(settings)
            if confirmation:
                await email_service.send_confirmation_email(subscription=sub)
            else:
                await email_service.send_welcome_email(subscription=sub)
    except Exception:
        logger.exception("Failed to send signup e-mail for subscription=%s", subscription_id)
    finally:
        db.close()


async def _run_curation_background(
    subscription_id: int,
    digest_id: int,
    send_email: bool,
    settings: Settings,
    session_factory: sessionmaker,
) -> None:
    db = session_factory()
    try:
        sub = db.get(Subscription, subscription_id)
        digest = db.get(WeeklyDigest, digest_id)
        if not sub or not digest:
            return
        pipeline = CurationPipeline(settings=settings)
        await pipeline.execute_digest(db, sub, digest, send_email_now=send_email)
    except Exception:
        # execute_digest already marks the digest as failed; this guards unexpected errors.
        logger.exception("Background curation crashed for subscription=%s digest=%s", subscription_id, digest_id)
        db.rollback()
        digest = db.get(WeeklyDigest, digest_id)
        if digest and digest.status == "generating":
            digest.status = "failed"
            digest.email_status = "skipped"
            digest.error_message = "Falha interna na curadoria. Tente novamente mais tarde."
            db.commit()
    finally:
        db.close()


@router.post("", response_model=SubscriptionResponse, status_code=status.HTTP_201_CREATED)
def create_subscription(
    payload: SubscriptionCreate,
    request: Request,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    session_factory: sessionmaker = Depends(get_session_factory),
) -> SubscriptionResponse:
    enforce(
        signup_limiter,
        client_ip(request),
        "Muitas assinaturas criadas a partir deste endereço. Tente novamente mais tarde.",
    )
    email = str(payload.email).lower()
    active_for_email = db.scalar(
        select(func.count(Subscription.id)).where(
            Subscription.email == email, Subscription.is_active.is_(True)
        )
    ) or 0
    if active_for_email >= settings.max_active_subscriptions_per_email:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Limite de assinaturas ativas para este e-mail atingido. Pause ou exclua uma existente.",
        )

    needs_confirmation = settings.confirmation_enforced
    sub = Subscription(
        email=email,
        topic=payload.topic,
        keywords=payload.keywords,
        preferred_domains=payload.preferred_domains,
        sources=payload.sources,
        language=payload.language,
        day_of_week=payload.day_of_week,
        preferred_time=payload.preferred_time,
        timezone=payload.timezone,
        lead_minutes=payload.lead_minutes,
        max_articles=payload.max_articles,
        lookback_days=payload.lookback_days,
        is_confirmed=not needs_confirmation,
        confirmed_at=None if needs_confirmation else utcnow(),
    )
    db.add(sub)
    db.commit()
    db.refresh(sub)

    # Throttle per recipient so the signup form cannot be used to flood a third-party inbox.
    if settings.is_smtp_configured and welcome_limiter.hit(email):
        background_tasks.add_task(
            _send_signup_email_background, sub.id, settings, session_factory, needs_confirmation
        )

    if needs_confirmation:
        return _to_pending_confirmation_response(sub)
    return _to_subscription_response(sub, settings)


@router.get("/manage/{manage_token}", response_model=SubscriptionResponse)
def get_subscription_for_management(
    manage_token: str,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> SubscriptionResponse:
    sub = _get_subscription_by_manage_token(db, manage_token)
    return _to_subscription_response(sub, settings)


@router.post("/manage/{manage_token}/confirm", response_model=SubscriptionResponse)
def confirm_subscription(
    manage_token: str,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> SubscriptionResponse:
    """
    Double opt-in. Deliberately a POST triggered by a button on the manage page:
    e-mail security scanners pre-fetch links with GET and must not confirm on their own.
    """
    sub = _get_subscription_by_manage_token(db, manage_token)
    if not sub.is_confirmed:
        sub.is_confirmed = True
        sub.confirmed_at = utcnow()
        db.commit()
        db.refresh(sub)
    return _to_subscription_response(sub, settings)


@router.patch("/manage/{manage_token}", response_model=SubscriptionResponse)
def update_subscription(
    manage_token: str,
    payload: SubscriptionUpdate,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> SubscriptionResponse:
    sub = _get_subscription_by_manage_token(db, manage_token)
    updates = payload.model_dump(exclude_unset=True)
    for field_name, value in updates.items():
        setattr(sub, field_name, value)
    db.commit()
    db.refresh(sub)
    return _to_subscription_response(sub, settings)


@router.delete("/manage/{manage_token}", status_code=status.HTTP_204_NO_CONTENT)
def delete_subscription(
    manage_token: str,
    db: Session = Depends(get_db),
) -> None:
    sub = _get_subscription_by_manage_token(db, manage_token)
    db.delete(sub)
    db.commit()


@router.post(
    "/manage/{manage_token}/run",
    response_model=TriggerCurationResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def trigger_manual_curation(
    manage_token: str,
    background_tasks: BackgroundTasks,
    payload: TriggerCurationRequest = TriggerCurationRequest(),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    session_factory: sessionmaker = Depends(get_session_factory),
) -> TriggerCurationResponse:
    """
    Reserve a manual edition and run the slow part (search + Gemini + e-mail) in the
    background. Poll GET /manage/{token}/digests/{digest_id} until status != "generating".
    """
    sub = _get_subscription_by_manage_token(db, manage_token)
    _require_confirmed(sub)

    # Each run costs Gemini quota, ~7 external API calls and possibly one e-mail.
    since = utcnow() - timedelta(days=1)
    manual_runs_today = db.scalar(
        select(func.count(WeeklyDigest.id)).where(
            WeeklyDigest.subscription_id == sub.id,
            WeeklyDigest.is_manual.is_(True),
            WeeklyDigest.created_at >= since,
        )
    ) or 0
    if manual_runs_today >= settings.manual_runs_per_subscription_per_day:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=(
                f"Limite de {settings.manual_runs_per_subscription_per_day} curadorias manuais "
                "por dia atingido para esta assinatura."
            ),
        )

    pipeline = CurationPipeline(settings=settings)
    try:
        # Manual triggers are always manual runs (own key, counted in the daily limit).
        digest, _ = pipeline.reserve_digest(db, sub, is_manual=True)
    except CurationInProgressError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    background_tasks.add_task(
        _run_curation_background, sub.id, digest.id, payload.send_email, settings, session_factory
    )
    return TriggerCurationResponse(
        digest=WeeklyDigestDetailResponse.model_validate(digest),
        email_dispatched=False,
        email_message="Curadoria iniciada; acompanhe o andamento nesta página.",
    )


@router.get("/manage/{manage_token}/digests/{digest_id}", response_model=WeeklyDigestDetailResponse)
def get_managed_digest(
    manage_token: str,
    digest_id: int,
    db: Session = Depends(get_db),
) -> WeeklyDigestDetailResponse:
    sub = _get_subscription_by_manage_token(db, manage_token)
    digest = db.scalar(
        select(WeeklyDigest)
        .options(selectinload(WeeklyDigest.articles))
        .where(WeeklyDigest.id == digest_id, WeeklyDigest.subscription_id == sub.id)
        .execution_options(populate_existing=True)
    )
    if not digest:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Edição não encontrada.")
    return WeeklyDigestDetailResponse.model_validate(digest)


@router.post("/manage/{manage_token}/test-email", response_model=TestEmailResponse)
async def send_test_email(
    manage_token: str,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> TestEmailResponse:
    sub = _get_subscription_by_manage_token(db, manage_token)
    _require_confirmed(sub)
    enforce(
        test_email_limiter,
        str(sub.id),
        "Limite de e-mails de teste atingido para esta assinatura. Tente novamente mais tarde.",
    )
    email_service = EmailService(settings)
    sent, message = await email_service.send_welcome_email(subscription=sub)
    return TestEmailResponse(sent=sent, message=message)
