import asyncio
import psycopg
import json
from pathlib import Path
from datetime import datetime, timedelta, timezone, time
from fastapi import WebSocket, WebSocketDisconnect
from fastapi.security import HTTPAuthorizationCredentials

from fastapi import FastAPI, Depends, Query, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from backend.database import get_db, connect_db
from backend.schemas import Transaction, Analystics
from backend.merchant import  router as merchant_router
from backend.auth import router as auth_router, get_current_user
from backend.ingestion import router as ingestion_router

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import  JSONResponse

from backend.security import check_rate_limit
from redis.exceptions import RedisError


app = FastAPI(
    title="FraudShield AI",
    version="2.0"
)

@app.exception_handler(RequestValidationError)
async def validation_exception_handler(
    request: Request,
    exc: RequestValidationError
):
    return JSONResponse(
        status_code=422,
        content={
            "details": "Invalid request data"
        }
    )

app.include_router(auth_router)
app.include_router(ingestion_router)
app.include_router(merchant_router)
from backend.razorpay_webhook import router as razorpay_webhook_router
app.include_router(razorpay_webhook_router)

@app.middleware("http")
async def api_rate_limit(request: Request, call_next):

    limits = {
        "/auth/login": 10,
        "/auth/register": 5
    }

    path = request.url.path

    if request.method == "POST" and path in limits:
        ip = request.client.host if request.client else "unknown"

        try:
            retry_after = await asyncio.to_thread(
                check_rate_limit,
                f"ip:{path}",
                ip,
                limits[path],
                60
            )
        except RedisError:
            return JSONResponse(
                status_code=503,
                content={"detail": "Service temporarily unavailable"}
            )

        if retry_after > 0:
            return JSONResponse(
                status_code=429,
                content={"detail": "Too many requests"},
                headers={"Retry-After": str(retry_after)}
            )

    return await call_next(request)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173"
    ],
    allow_methods=["GET","POST","DELETE"],
    allow_headers=["*"]
)

@app.get("/health")
def health(conn=Depends(get_db)):
    conn.execute("SELECT 1").fetchone()

    return{
        "status": "healthy",
        "database": "connected"
    }

@app.get("/transactions", response_model=list[Transaction])
def transactions(
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    conn=Depends(get_db),
    current_user=Depends(get_current_user)
):
    return conn.execute("""
        SELECT * FROM transactions
        WHERE (%s OR user_id = %s)
        ORDER BY processed_at DESC, transaction_id DESC
        LIMIT %s OFFSET %s
    """, (
        current_user['role'] == "admin",
        str(current_user["user_id"]),
        limit,
        offset
    )).fetchall()

@app.get("/alerts", response_model=list[Transaction])
def alerts(
    limit: int=Query(100, ge=1, le=500),
    conn=Depends(get_db),
    current_user=Depends(get_current_user)
):
    return conn.execute("""
        SELECT * FROM transactions
        WHERE flagged = TRUE
        AND (%s OR user_id = %s)
        ORDER BY risk_score DESC
        LIMIT %s 
    """, (
        current_user["role"] == "admin",
        str(current_user["user_id"]),
        limit,)).fetchall()

@app.get("/analytics", response_model=Analystics)
def analytics(conn=Depends(get_db),
              current_user=Depends(get_current_user)
):

    return conn.execute("""
        SELECT
            COUNT(*) AS total_transactions,
            COUNT(*) FILTER (WHERE flagged)
                AS flagged_transactions,
            
            COALESCE(SUM(amount), 0)
                AS total_amount,
            
            COALESCE(
                SUM(amount) FILTER (WHERE flagged),
                0
            ) AS flagged_amount,
            
            COALESCE(
                ROUND(
                    100.0*(COUNT(*) FILTER (WHERE flagged))
                    /NULLIF(COUNT(*), 0),
                    2
                ),
                0
            ) AS alert_rate
        FROM transactions
        WHERE (%s OR user_id=%s)
    """, (
        current_user["role"] == "admin",
        str(current_user["user_id"])
    )).fetchone()

@app.get(
    "/users/{user_id}/transactions",
    response_model=list[Transaction]
)

def user_transactions(
    user_id: str,
    limit: int=Query(100, ge=1, le=500),
    conn=Depends(get_db),
    current_user=Depends(get_current_user)
):
    if (
        current_user["role"] != "admin"
        and str(current_user["user_id"]) != user_id
    ):
        raise HTTPException(
            status_code=403,
            detail="Access denied"
        )
    return conn.execute("""
        SELECT *
        FROM transactions
        WHERE user_id = %s
        ORDER BY processed_at DESC
        LIMIT %s
    """, (user_id, limit)).fetchall()

def load_live_alerts(tocken: str):
    with connect_db() as conn:
        user = get_current_user(
            credentials=HTTPAuthorizationCredentials(
                scheme="Bearer",
                credentials=tocken
            ),
            conn=conn
        )

        rows = conn.execute("""
            SELECT *
            FROM transactions
            WHERE flagged = TRUE
            AND (%s OR user_id = %s)
            ORDER BY processed_at DESC,
                     transaction_id DESC
            LIMIT 100
        """, (
            user["role"] == "admin",
            str(user["user_id"])
        )).fetchall()
    return [
        Transaction.model_validate(row).model_dump(
            mode="json"
        )
        for row in rows
    ]

@app.websocket("/ws/alerts")
async def live_alerts(websocket: WebSocket):

    allowed_origins = {
        "http://localhost:5173",
        "http://127.0.0.1:5173"
    }

    origin = websocket.headers.get("origin")

    if origin is not None and origin not in allowed_origins:
        await websocket.close(code=1008)
        return

    await websocket.accept()

    try:
        token = await asyncio.wait_for(
            websocket.receive_text(),
            timeout=10
        )

        if not token or len(token) > 4096:
            await websocket.close(code=1008)
            return

        previous = None

        while True:
            alerts = await asyncio.to_thread(
                load_live_alerts,
                token
            )
            if alerts != previous:
                await websocket.send_json({
                    "type": "alerts",
                    "alerts": alerts
                })

                previous = alerts

            try:
                await asyncio.wait_for(
                    websocket.receive_text(),
                    timeout=3
                )
            except TimeoutError:
                continue

            await websocket.close(code=1008)
            return
        
    except WebSocketDisconnect:
        pass

    except(HTTPException, TimeoutError):
        await websocket.close(code=1008)

    except psycopg.Error:
        await websocket.close(code=1011)
    
@app.get("/forecast/activity")
def activity_forecast(
    conn=Depends(get_db),
    current_user=Depends(get_current_user)
):
    today = datetime.now(timezone.utc).date()
    start = today - timedelta(days=28)
    target = today + timedelta(days=1)

    rows = conn.execute("""
        SELECT
            (processed_at AT TIME ZONE 'UTC')::date AS day,
            COUNT(*) AS transactions,
            COUNT(*) FILTER (WHERE flagged) AS flagged
        FROM transactions
        WHERE user_id = %s
          AND data_source = 'compatible_features'
          AND processed_at >= %s
          AND processed_at < %s
        GROUP BY 1
        ORDER BY 1
    """, (
        str(current_user["user_id"]),
        datetime.combine(start, time.min, tzinfo=timezone.utc),
        datetime.combine(today, time.min, tzinfo=timezone.utc)
    )).fetchall()

    report = {
        "status": "insufficient_history",
        "source": "compatible_features",
        "timezone": "UTC",
        "observed_days": len(rows),
        "required_days": 28,
        "forecast_date": target.isoformat(),
        "method": "Four-week weekday average",
        "history": [
            {
                "day": row["day"].isoformat(),
                "transactions": row["transactions"],
                "flagged": row["flagged"]
            }
            for row in rows
        ],
        "prediction": None
    }

    if len(rows) < 28:
        return report

    matching = [
        row for row in rows
        if row["day"].weekday() == target.weekday()
    ]

    transactions = round(
        sum(row["transactions"] for row in matching)
        / len(matching)
    )

    flagged = round(
        sum(row["flagged"] for row in matching)
        / len(matching)
    )

    report["status"] = "ready"
    report["prediction"] = {
        "transactions": transactions,
        "flagged": flagged,
        "flagged_rate": round(
            100 * flagged / transactions, 2
        ) if transactions else None
    }

    return report