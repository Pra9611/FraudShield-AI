import json
from hashlib import sha256
from fastapi import Header
from psycopg.types.json import Jsonb
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import ConfigDict, Field, create_model
from confluent_kafka import Producer, KafkaException

from backend.auth import get_current_user
from backend.security import enforce_rate_limit
from backend.database import get_db
from src.inference import high, low, extra


router = APIRouter(
    prefix="/ingestion",
    tags=["Transaction Ingestion"]
)


# Input validation
Amount = Annotated[
    Decimal,
    Field(gt=0, max_digits=16, decimal_places=4)
]

Category = Annotated[
    str,
    Field(strict=True, max_length=256)
]

Numeric = Annotated[
    float,
    Field(
        strict=True,
        allow_inf_nan=False,
        ge=-3.4e38,
        le=3.4e38
    )
]

fields = {
    "TransactionAmt": (Amount, ...),
    "TransactionDT": (
        Annotated[int, Field(strict=True, ge=0, le=2**63-1)],
        ...
    )
}

for col in high + low:
    fields[col] = (Category | None, ...)

for col in extra:
    fields[col] = (Numeric | None, ...)


TransactionRequest = create_model(
    "TransactionRequest",
    __config__=ConfigDict(extra="forbid"),
    **fields
)

@router.post("/transactions", status_code=202)
def ingest_transaction(
    payload: TransactionRequest,
    idempotency_key: str = Header(
        ...,
        alias="Idempotency-Key",
        min_length=1,
        max_length=128,
        pattern=r"^[A-Za-z0-9._:-]+$"
    ),
    conn=Depends(get_db),
    current_user=Depends(get_current_user)
):
    user_id = str(current_user["user_id"])

    enforce_rate_limit(
        "ingestion-user", user_id, 60, 60
    )

    event = payload.model_dump(mode="json")

    request_hash = sha256(
        json.dumps(
            event,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False
        ).encode()
    ).hexdigest()

    row = conn.execute("""
        SELECT nextval(
            'ingested_transaction_id_seq'
        ) AS transaction_id
    """).fetchone()

    transaction_id = row["transaction_id"]

    event["TransactionID"] = transaction_id
    event["user_id"] = user_id
    event["data_source"] = "compatible_features"
    event["amount_exact"] = str(payload.TransactionAmt)
    event["TransactionAmt"] = float(payload.TransactionAmt)

    saved = conn.execute("""
        INSERT INTO transaction_outbox (
            transaction_id,
            user_id,
            idempotency_key,
            request_hash,
            payload
        )
        VALUES (%s, %s::uuid, %s, %s, %s)
        ON CONFLICT (user_id, idempotency_key)
        DO NOTHING
        RETURNING transaction_id, request_hash
    """, (
        transaction_id,
        user_id,
        idempotency_key,
        request_hash,
        Jsonb(event)
    )).fetchone()

    if saved is None:
        saved = conn.execute("""
            SELECT transaction_id, request_hash
            FROM transaction_outbox
            WHERE user_id = %s::uuid
            AND idempotency_key = %s
        """, (user_id, idempotency_key)).fetchone()

        if saved is None:
            raise HTTPException(
                status_code=503,
                detail="Please retry the request"
            )

        if saved["request_hash"] != request_hash:
            raise HTTPException(
                status_code=409,
                detail="Idempotency key already used"
            )

    conn.commit()

    return {
        "transaction_id": saved["transaction_id"],
        "status": "queued"
    }