import hashlib
import re
import secrets
import json
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response
from fastapi.security import APIKeyHeader
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator

from .auth import get_current_user
from .database import get_db
from .ingestion import TransactionRequest, ingest_transaction
from .security import enforce_rate_limit

router = APIRouter(
    prefix="/merchant",
    tags=["Merchant Integration"]
)

key_header = APIKeyHeader(
    name="X-API-Key",
    auto_error=False
)


class KeyRequest(BaseModel):
    name: str = Field(min_length=1, max_length=80)


def hash_key(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


@router.post("/keys", status_code=201)
def create_key(
    body: KeyRequest,
    response: Response,
    conn=Depends(get_db),
    user=Depends(get_current_user)
):
    user_id = str(user["user_id"])

    enforce_rate_limit("merchant-key-create", user_id, 5, 60)

    name = body.name.strip()

    if not name:
        raise HTTPException(422, "Key name is required")

    secret = "fs_test_" + secrets.token_hex(32)

    row = conn.execute("""
        INSERT INTO merchant_api_keys
            (key_id, user_id, name, key_prefix, key_hash)
        VALUES (%s, %s, %s, %s, %s)

        RETURNING key_id, name, key_prefix,
                  scope, created_at, expires_at

    """, (
        uuid4(),
        user_id,
        name,
        secret[:20],
        hash_key(secret)
    )).fetchone()

    conn.commit()

    response.headers["Cache-Control"] = "no-store"

    return {**dict(row), "api_key": secret}


@router.get("/keys")
def list_keys(
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    conn=Depends(get_db),
    user=Depends(get_current_user)
):
    user_id = str(user["user_id"])

    enforce_rate_limit("merchant-key-manage", user_id, 60, 60)

    rows = conn.execute("""
        SELECT key_id, name, key_prefix, scope,
               created_at, expires_at, revoked_at
        FROM merchant_api_keys
        WHERE user_id = %s
        ORDER BY created_at DESC, key_id DESC
        LIMIT %s OFFSET %s

    """, (user_id, limit, offset)).fetchall()

    return {"keys": rows}


@router.delete("/keys/{key_id}", status_code=204)
def revoke_key(
    key_id: UUID,
    conn=Depends(get_db),
    user=Depends(get_current_user)
):
    user_id = str(user["user_id"])

    enforce_rate_limit("merchant-key-manage", user_id, 60, 60)

    row = conn.execute("""
        UPDATE merchant_api_keys
        SET revoked_at = COALESCE(revoked_at, NOW())
        WHERE key_id = %s AND user_id = %s
        RETURNING key_id

    """, (key_id, user_id)).fetchone()

    if row is None:
        raise HTTPException(404, "API key not found")

    conn.commit()

    return Response(status_code=204)


def get_merchant_user(
    request: Request,
    api_key=Depends(key_header),
    conn=Depends(get_db)
):
    ip = request.client.host if request.client else "unknown"

    enforce_rate_limit("merchant-auth-ip", ip, 120, 60)

    unauthorized = HTTPException(
        401,
        "Invalid or expired API key",
        headers={"WWW-Authenticate": "APIKey"}
    )

    if not api_key or not re.fullmatch(
        r"fs_test_[a-f0-9]{64}", api_key
    ):
        raise unauthorized

    user = conn.execute("""
        SELECT u.user_id

        FROM merchant_api_keys k

        JOIN users u ON u.user_id = k.user_id

        WHERE k.key_hash = %s
          AND k.scope = 'transactions:write'
          AND k.revoked_at IS NULL
          AND k.expires_at > NOW()
          AND u.is_active = TRUE

    """, (hash_key(api_key),)).fetchone()

    if user is None:
        raise unauthorized

    return user


@router.post("/transactions", status_code=202)
def merchant_transaction(
    payload: TransactionRequest,

    idempotency_key: str = Header(
        ...,
        alias="Idempotency-Key",
        min_length=1,
        max_length=128,
        pattern=r"^[A-Za-z0-9._:-]+$"
    ),

    conn=Depends(get_db),
    user=Depends(get_merchant_user)
):
    return ingest_transaction(
        payload=payload,
        idempotency_key=idempotency_key,
        conn=conn,
        current_user=user
    )

# Ordinary payment events are separate from model-compatible transactions.
# All currently issued keys are test-mode keys. Never invent model features.

class PaymentEventRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event_id: str = Field(
        min_length=1, max_length=128, pattern=r"^[A-Za-z0-9._:-]+$",
        description="Stable ID for this event; reuse it on retries."
    )
    payment_id: str = Field(
        min_length=1, max_length=128, pattern=r"^[A-Za-z0-9._:-]+$",
        description="Opaque merchant/payment-provider reference, not a card number."
    )
    amount: Decimal = Field(gt=0, max_digits=16, decimal_places=4)
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    occurred_at: AwareDatetime
    payment_method: Literal[
        "card", "upi", "net_banking", "wallet", "bank_transfer", "cash", "other"
    ]
    payment_status: Literal["authorized", "paid", "failed", "refunded", "disputed"]
    customer_ref: UUID | None = Field(
        default=None,
        description="Optional pseudonymous customer UUID. No personal identifiers."
    )

    @field_validator("occurred_at")
    @classmethod
    def normalize_time(cls, value: datetime) -> datetime:
        value = value.astimezone(timezone.utc)
        if value > datetime.now(timezone.utc) + timedelta(minutes=5):
            raise ValueError("occurred_at is too far in the future")
        return value

    @field_validator("amount")
    @classmethod
    def normalize_amount(cls, value: Decimal) -> Decimal:
        return value.quantize(Decimal("0.0001"))


_PAYMENT_COLUMNS = """
    event_id, payment_id, amount, currency, occurred_at, payment_method,
    payment_status, customer_ref, received_at, mode, scoring_status
"""


def _payment_event_response(row):
    event = dict(row)
    event["amount"] = format(event["amount"], "f")
    event["risk_score"] = None
    return event


@router.post(
    "/payment-events",
    status_code=201,
    responses={
        200: {"description": "Identical retry; existing event returned"},
        409: {"description": "Event ID was already used with different data"}
    },
    summary="Receive an ordinary business payment event (test mode)"
)
def receive_payment_event(
    body: PaymentEventRequest,
    response: Response,
    conn=Depends(get_db),
    user=Depends(get_merchant_user)
):
    user_id = str(user["user_id"])
    enforce_rate_limit("merchant-payment-events", user_id, 60, 60)

    payload = body.model_dump(mode="json")
    request_hash = hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
        .encode("utf-8")
    ).hexdigest()

    # _PAYMENT_COLUMNS is a static, internal column list. Values are parameters.
    saved = conn.execute(f"""
        INSERT INTO merchant_payment_events (
            user_id, event_id, payment_id, amount, currency, occurred_at,
            payment_method, payment_status, customer_ref, request_hash
        )
        VALUES (%s::uuid, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (user_id, event_id) DO NOTHING
        RETURNING {_PAYMENT_COLUMNS}
    """, (
        user_id, body.event_id, body.payment_id, body.amount, body.currency,
        body.occurred_at, body.payment_method, body.payment_status,
        body.customer_ref, request_hash
    )).fetchone()

    if saved is None:
        existing = conn.execute(f"""
            SELECT {_PAYMENT_COLUMNS}, request_hash
            FROM merchant_payment_events
            WHERE user_id = %s::uuid AND event_id = %s
        """, (user_id, body.event_id)).fetchone()

        if existing is None:
            raise HTTPException(503, "Please retry the request")
        if existing["request_hash"] != request_hash:
            raise HTTPException(409, "Event ID already used with different data")

        saved = dict(existing)
        saved.pop("request_hash")
        response.status_code = 200

    conn.commit()
    response.headers["Cache-Control"] = "no-store"
    return _payment_event_response(saved)


@router.get(
    "/payment-events",
    summary="List your own received payment events"
)
def list_payment_events(
    response: Response,
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    conn=Depends(get_db),
    user=Depends(get_current_user)
):
    user_id = str(user["user_id"])
    enforce_rate_limit("merchant-payment-events-read", user_id, 60, 60)

    rows = conn.execute(f"""
        SELECT {_PAYMENT_COLUMNS}
        FROM merchant_payment_events
        WHERE user_id = %s::uuid
        ORDER BY received_at DESC, event_id DESC
        LIMIT %s OFFSET %s
    """, (user_id, limit, offset)).fetchall()

    response.headers["Cache-Control"] = "no-store"
    return {
        "events": [_payment_event_response(row) for row in rows],
        "limit": limit,
        "offset": offset
    }
