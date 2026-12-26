from datetime import datetime
from uuid import UUID
import secrets

from fastapi import APIRouter,  Depends, HTTPException
from fastapi.security import HTTPBearer
from jwt.exceptions import InvalidTokenError

from pydantic import BaseModel,  EmailStr, Field, SecretStr
from backend.security import enforce_rate_limit
from backend.database import get_db

from backend.security import (
    hash_password,
    verify_password,
    create_access_token,
    decode_access_token
)

router = APIRouter(prefix="/auth", tags=["Authentication"])

bearer = HTTPBearer(auto_error=False)

timing_hash = hash_password(secrets.token_urlsafe(32))

class RegisterRequest(BaseModel):
    full_name: str = Field(min_length=1, max_length=100)
    email: EmailStr
    password: SecretStr = Field(min_length=12, max_length=128)
    confirm_password: SecretStr

class LoginRequest(BaseModel):
    email: EmailStr
    password: SecretStr = Field(min_length=1, max_length=128)

class UserProfile(BaseModel):
    user_id: UUID
    full_name: str
    email: EmailStr
    role: str
    is_active: bool
    created_at: datetime

@router.post(
    "/register",
    response_model=UserProfile,
    status_code=201
)

def register(data: RegisterRequest, conn=Depends(get_db)):

    password = data.password.get_secret_value()

    if password != data.confirm_password.get_secret_value():
        raise HTTPException(
            status_code=400,
            details="Passwords do not match"
        )
    name = data.full_name.strip()

    if not name:
        raise HTTPException(400, "Name cannot be empty")

    email = data.email.lower().strip()

    hashed = hash_password(password)

    user = conn.execute("""
        INSERT INTO users (full_name, email, password_hash)
        VALUES (%s, %s, %s)
        ON CONFLICT (email) DO NOTHING
        RETURNING user_id, full_name, email,
                  role, is_active, created_at
    """, (name, email, hashed)).fetchone()

    if user is None:
        raise HTTPException(
            status_code=400,
            detail="Email already registered"
        )
    conn.commit()

    return user

@router.post("/login")
def login(data: LoginRequest, conn=Depends(get_db)):

    email = data.email.lower().strip()

    enforce_rate_limit("login-account", email, 5, 60)

    user = conn.execute("""
        SELECT user_id, password_hash, is_active
        FROM users
        WHERE email = %s
    """, (email,)).fetchone()

    stored_hash = (
        user["password_hash"] if user else timing_hash
    )

    valid = verify_password(
        data.password.get_secret_value(),
        stored_hash
    )

    if not user or not valid or not user["is_active"]:
        raise HTTPException(
            status_code=401,
            detail="Invalid login credentials"
        )

    token = create_access_token(str(user["user_id"]))

    return {
        "access_token": token,
        "token_type": "bearer"
    }

def get_current_user(
    credentials=Depends(bearer),
    conn=Depends(get_db)
):
    if credentials is None:
        raise HTTPException(
            401, "Authentication required",
            headers={"WWW-Authenticate": "Bearer"}
        )

    try:
        user_id = UUID(
            decode_access_token(credentials.credentials)
        )

    except (InvalidTokenError, ValueError, TypeError):
        raise HTTPException(
            401, "Invalid or expired token",
            headers={"WWW-Authenticate": "Bearer"}
        )

    user = conn.execute("""
        SELECT user_id, full_name, email,
               role, is_active, created_at
        FROM users
        WHERE user_id = %s
    """, (user_id,)).fetchone()

    if not user or not user["is_active"]:
        raise HTTPException(401, "Account unavailable")

    return user


def require_admin(user=Depends(get_current_user)):

    if user["role"] != "admin":
        raise HTTPException(403, "Admin access required")

    return user


@router.get("/me", response_model=UserProfile)
def profile(user=Depends(get_current_user)):
    return user
    