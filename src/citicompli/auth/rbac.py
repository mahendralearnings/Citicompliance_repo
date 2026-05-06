"""
CitiCompli — JWT Authentication + Role-Based Access Control

4 roles, in descending permission order:
    compliance_officer  — full access: can trigger agents, approve, file
    analyst             — can run analysis and draft SOPs, cannot file
    auditor             — read-only + full audit trail access
    viewer              — read-only: results and reports only

Interview note: "RBAC isn't just enforced in application code — the
IAM per-agent roles (Phase 5) enforce it at infrastructure level.
An Analyst JWT can call /api/v3/crew/analyze, but the SOP Drafter
Agent's IAM role only allows S3 PutObject on /drafts/*. Even if
someone bypasses the API, the agent itself cannot file."
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from enum import Enum
from functools import wraps
from typing import Any, Callable

import structlog
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import JWTError, jwt
from passlib.context import CryptContext
from pydantic import BaseModel
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from citicompli.config import settings

log = structlog.get_logger(__name__)

# ─── Password hashing ─────────────────────────────────────────────────────────
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
security    = HTTPBearer()


# ─── Role enum ────────────────────────────────────────────────────────────────

class Role(str, Enum):
    COMPLIANCE_OFFICER = "compliance_officer"
    ANALYST            = "analyst"
    AUDITOR            = "auditor"
    VIEWER             = "viewer"


# Role hierarchy: higher index = more permissions
ROLE_HIERARCHY = [
    Role.VIEWER,
    Role.AUDITOR,
    Role.ANALYST,
    Role.COMPLIANCE_OFFICER,
]

def role_rank(role: Role) -> int:
    return ROLE_HIERARCHY.index(role)


# ─── JWT token models ─────────────────────────────────────────────────────────

class TokenPayload(BaseModel):
    sub: str          # user email
    role: Role
    exp: datetime


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    role: Role
    expires_in: int   # seconds


# ─── Token utilities ──────────────────────────────────────────────────────────

def create_access_token(email: str, role: Role) -> TokenResponse:
    expire = datetime.now(UTC) + timedelta(minutes=settings.jwt_access_token_expire_minutes)
    payload = {"sub": email, "role": role.value, "exp": expire}
    token = jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)
    return TokenResponse(
        access_token=token,
        role=role,
        expires_in=settings.jwt_access_token_expire_minutes * 60,
    )


def decode_token(token: str) -> TokenPayload:
    try:
        data = jwt.decode(token, settings.jwt_secret_key, algorithms=[settings.jwt_algorithm])
        return TokenPayload(sub=data["sub"], role=Role(data["role"]), exp=data["exp"])
    except JWTError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc


# ─── FastAPI dependencies ─────────────────────────────────────────────────────

def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(security),
) -> TokenPayload:
    return decode_token(credentials.credentials)


def require_role(minimum_role: Role) -> Callable[..., Any]:
    """
    FastAPI dependency factory. Usage:
        @router.post("/analyze")
        async def analyze(user=Depends(require_role(Role.ANALYST))):
            ...
    """
    def dependency(user: TokenPayload = Depends(get_current_user)) -> TokenPayload:
        if role_rank(user.role) < role_rank(minimum_role):
            log.warning(
                "rbac_denied",
                user=user.sub,
                user_role=user.role,
                required_role=minimum_role,
            )
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Role '{minimum_role.value}' or higher required. Your role: '{user.role.value}'",
            )
        log.info("rbac_allowed", user=user.sub, role=user.role)
        return user
    return dependency


# ─── Role permission matrix (for documentation + tests) ───────────────────────

PERMISSIONS: dict[str, set[Role]] = {
    # Analysis operations
    "run_analysis":         {Role.ANALYST, Role.COMPLIANCE_OFFICER},
    "view_analysis":        {Role.ANALYST, Role.COMPLIANCE_OFFICER, Role.AUDITOR, Role.VIEWER},
    "view_audit_trail":     {Role.AUDITOR, Role.COMPLIANCE_OFFICER},

    # SOP / Draft operations
    "create_sop_draft":     {Role.ANALYST, Role.COMPLIANCE_OFFICER},
    "view_sop_draft":       {Role.ANALYST, Role.COMPLIANCE_OFFICER, Role.AUDITOR},

    # Filing operations (compliance officer only)
    "approve_filing":       {Role.COMPLIANCE_OFFICER},
    "submit_filing":        {Role.COMPLIANCE_OFFICER},

    # Agent operations
    "invoke_v1_rag":        {Role.ANALYST, Role.COMPLIANCE_OFFICER, Role.AUDITOR, Role.VIEWER},
    "invoke_v2_agent":      {Role.ANALYST, Role.COMPLIANCE_OFFICER},
    "invoke_v3_crew":       {Role.ANALYST, Role.COMPLIANCE_OFFICER},
}


def can(user_role: Role, permission: str) -> bool:
    """Check if a role has a specific permission."""
    allowed_roles = PERMISSIONS.get(permission, set())
    return user_role in allowed_roles


# ─── Auth utilities ───────────────────────────────────────────────────────────

def hash_password(plain: str) -> str:
    return pwd_context.hash(plain)


def verify_password(plain: str, hashed: str) -> bool:
    try:
        return pwd_context.verify(plain, hashed)
    except Exception:
        # Invalid/corrupt hashes should not crash auth requests.
        log.warning("invalid_password_hash_encountered")
        return False


def authenticate_user(email: str, password: str) -> TokenPayload | None:
    """
    Lookup user in DB, verify password, return token payload.
    Returns None if authentication fails (caller raises 401).
    """
    engine = create_engine(settings.postgres_dsn, pool_pre_ping=True)
    with Session(engine) as session:
        row = session.execute(
            text("SELECT email, hashed_password, role FROM users WHERE email = :email AND is_active = TRUE"),
            {"email": email},
        ).fetchone()

    if row is None:
        return None
    if not verify_password(password, row.hashed_password):
        return None

    return TokenPayload(
        sub=row.email,
        role=Role(row.role),
        exp=datetime.now(UTC) + timedelta(minutes=settings.jwt_access_token_expire_minutes),
    )
