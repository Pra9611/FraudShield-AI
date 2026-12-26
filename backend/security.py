import os
import jwt
from pathlib import Path
from hashlib import sha256
from uuid import uuid4
from redis import Redis
from redis.exceptions import RedisError
from fastapi import HTTPException
from pwdlib import PasswordHash
from backend.database import config

from datetime import datetime, timedelta, timezone

SECRET_KEY = config["JWT_SECRET"].strip()
ALGORITHM = "HS256"
TOKEN_EXPIRE_MINUTES = 30

password_hasher = PasswordHash.recommended()

def hash_password(password: str) -> str:
    return password_hasher.hash(password)

def verify_password(
        password: str,
        hashed_password: str
) -> bool:
    return password_hasher.verify(
        password, hashed_password
    )

def create_access_token(user_id: str) -> str:
    now = datetime.now(timezone.utc)

    payload = {
        "sub": user_id,
        "iat": now,
        "exp": now + timedelta(
            minutes=TOKEN_EXPIRE_MINUTES
        )
    }

    return jwt.encode(
        payload,
        SECRET_KEY,
        algorithm=ALGORITHM
    )

def decode_access_token(token: str) -> str:
    payload = jwt.decode(
        token,
        SECRET_KEY,
        algorithms=[ALGORITHM],
        options={"require": ["sub", "iat", "exp"]}
    )

    return payload["sub"]

redis_password = os.getenv("REDIS_PASSWORD")

if not redis_password:
    redis_password = next(
        line.split("=", 1)[1].strip()
        for line in (
            Path(__file__).resolve().parents[1] / ".env"
        ).read_text(encoding="utf-8-sig").splitlines()
        if line.startswith("REDIS_PASSWORD=")
    )

rate_redis = Redis(
    host=os.getenv("REDIS_HOST", "127.0.0.1"),
    port=6379,
    password=redis_password,
    socket_connect_timeout=3,
    socket_timeout=3
)

RATE_LIMIT_SCRIPT = rate_redis.register_script("""
local key = KEYS[1]
local limit = tonumber(ARGV[1])
local window = tonumber(ARGV[2])

local t = redis.call('TIME')
local now = tonumber(t[1]) * 1000
    + math.floor(tonumber(t[2]) / 1000)

redis.call('ZREMRANGEBYSCORE', key, '-inf', now - window)

if redis.call('ZCARD', key) >= limit then
    local oldest = redis.call(
        'ZRANGE', key, 0, 0, 'WITHSCORES'
    )[2]

    return math.max(1, math.ceil(
        (tonumber(oldest) + window - now) / 1000
    ))
end

redis.call('ZADD', key, now, ARGV[3])
redis.call('PEXPIRE', key, window)

return 0
""")


def check_rate_limit(scope, identifier, limit, window=60):
    digest = sha256(identifier.encode()).hexdigest()
    key = f"fraudshield:rate:{scope}:{digest}"

    return int(RATE_LIMIT_SCRIPT(
        keys=[key],
        args=[limit, window * 1000, uuid4().hex]
    ))

def enforce_rate_limit(scope, identifier, limit, window=60):
    try:
        retry_after = check_rate_limit(
            scope, identifier, limit, window
        )
    except RedisError:
        raise HTTPException(
            status_code=503,
            detail="Service temporarily unavailable"
        )

    if retry_after > 0:
        raise HTTPException(
            status_code=429,
            detail="Too many requests",
            headers={"Retry-After": str(retry_after)}
        )