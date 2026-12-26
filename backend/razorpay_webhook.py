"""Single-account Razorpay TEST-mode webhook receiver.

Disabled until the operator configures the test-only endpoint on an HTTPS
staging host. Never reuse the signing secret for a live-mode webhook.
The existing test event store is reused; no payment is charged or scored.
"""
import hashlib
import hmac
import json
import os
import re
from datetime import datetime, timezone
from decimal import Decimal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool

from .database import connect_db
from .merchant import PaymentEventRequest, receive_payment_event

router = APIRouter(prefix="/merchant", tags=["Merchant Integration"])
MAX_BODY = 256 * 1024
METHODS = {
    "card": "card", "upi": "upi", "netbanking": "net_banking",
    "wallet": "wallet", "bank_transfer": "bank_transfer", "cash": "cash",
}


def configuration():
    if os.environ.get("RAZORPAY_TEST_WEBHOOK_ENABLED") != "1":
        raise HTTPException(503, "Test webhook not configured")
    secret = os.environ.get("RAZORPAY_TEST_WEBHOOK_SECRET", "")
    account = os.environ.get("RAZORPAY_TEST_WEBHOOK_ACCOUNT_ID", "")
    try:
        owner = UUID(os.environ.get("RAZORPAY_TEST_WEBHOOK_USER_ID", ""))
    except ValueError:
        raise HTTPException(503, "Test webhook not configured") from None
    if (
        not re.fullmatch(r"[a-fA-F0-9]{64}", secret)
        or not re.fullmatch(r"acc_[A-Za-z0-9]{1,100}", account)
    ):
        raise HTTPException(503, "Test webhook not configured")
    return secret.encode("utf-8"), account, owner


def strict_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key")
        result[key] = value
    return result


def verify_and_normalize(raw, signature, secret, account):
    # Verify the exact received bytes BEFORE decoding/parsing the JSON.
    if not isinstance(signature, str) or not re.fullmatch(r"[A-Fa-f0-9]{64}", signature):
        raise HTTPException(401, "Invalid webhook signature")
    expected = hmac.new(secret, raw, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, signature.lower()):
        raise HTTPException(401, "Invalid webhook signature")
    try:
        envelope = json.loads(raw, object_pairs_hook=strict_object)
        if not isinstance(envelope, dict) or envelope.get("entity") != "event":
            raise ValueError
        if envelope.get("account_id") != account:
            raise HTTPException(403, "Webhook account mismatch")
        # This endpoint handles captured INR payments only.
        if envelope.get("event") != "payment.captured":
            return None
        p = envelope["payload"]["payment"]["entity"]
        if (
            not isinstance(p, dict)
            or p.get("entity") != "payment"
            or p.get("status") != "captured"
            or p.get("captured") is not True
            or p.get("currency") != "INR"
        ):
            raise ValueError
        pid = p.get("id")
        amount = p.get("amount")
        created = p.get("created_at")
        method = p.get("method")
        if (
            not isinstance(pid, str)
            or not re.fullmatch(r"pay_[A-Za-z0-9]{1,100}", pid)
            or type(amount) is not int
            or not 0 < amount <= 99_999_999_999_999
            or type(created) is not int
            or created <= 0
            or not isinstance(method, str)
        ):
            raise ValueError
        # Use the same stable payment ID as razorpay_test_checkout.py.
        # Retries and earlier imports of this capture share one event row.
        # The timestamp is payment creation time, not capture time.
        return PaymentEventRequest(
            event_id=f"rzp_test:{pid}:captured",
            payment_id=pid,
            amount=Decimal(amount) / Decimal(100),
            currency="INR",
            occurred_at=datetime.fromtimestamp(created, timezone.utc),
            payment_method=METHODS.get(method, "other"),
            payment_status="paid",
        )
    except (KeyError, TypeError, ValueError, OverflowError, OSError, ValidationError, RecursionError):
        # Never echo payloads, provider card data, PII or errors containing input.
        raise HTTPException(422, "Unsupported or malformed test payment event") from None


def save_for_configured_owner(event, owner):
    # Ownership is server-controlled, never selected from the request.
    # Reuse existing validated storage, rate limiting and idempotency.
    with connect_db() as conn:
        user = conn.execute(
            "SELECT user_id FROM users WHERE user_id = %s AND is_active = TRUE",
            (owner,),
        ).fetchone()
        if user is None:
            raise HTTPException(403, "Webhook owner unavailable")
        response = Response(status_code=201)
        receive_payment_event(body=event, response=response, conn=conn, user=user)
        return response.status_code == 200


@router.post("/webhooks/razorpay/test")
async def razorpay_test_webhook(request: Request):
    secret, account, owner = configuration()
    signatures = request.headers.getlist("x-razorpay-signature")
    if len(signatures) != 1:
        raise HTTPException(401, "Invalid webhook signature")
    length = request.headers.get("content-length")
    if length is not None:
        try:
            size = int(length)
        except ValueError:
            raise HTTPException(400, "Invalid content length") from None
        if size < 0:
            raise HTTPException(400, "Invalid content length")
        if size > MAX_BODY:
            raise HTTPException(413, "Webhook payload too large")
    chunks = bytearray()
    async for part in request.stream():
        if len(chunks) + len(part) > MAX_BODY:
            raise HTTPException(413, "Webhook payload too large")
        chunks.extend(part)
    event = verify_and_normalize(bytes(chunks), signatures[0], secret, account)
    if event is None:
        return {"received": True, "ignored": True, "mode": "test"}
    duplicate = await run_in_threadpool(save_for_configured_owner, event, owner)
    # Acknowledge only after the existing storage method commits.
    return {"received": True, "duplicate": duplicate, "mode": "test"}
