import logging
import os
from hashlib import sha256
from pathlib import Path
from typing import Annotated
from urllib.parse import urlsplit

import boto3
import jwt
import psycopg
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from dotenv import load_dotenv
from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials
from pydantic import BaseModel, ConfigDict, Field, RootModel, ValidationError

from app.chat_memory import ChatMemory, apply_chat_memory_schema
from app.file_handling.artifacts import ArtifactService, apply_artifact_schema
from app.file_handling.s3_compatible import S3ObjectStorage

logger = logging.getLogger(__name__)
PORTFOLIO_BUCKET = "uploads"
PORTFOLIO_SOURCE = "Neon Object Storage"
MAX_PORTFOLIO_BYTES = 256 * 1024
MAX_PORTFOLIO_HOLDINGS = 500


class Holding(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ticker: str = Field(pattern=r"^[A-Za-z0-9^][A-Za-z0-9.^=&_-]{0,31}$")
    quantity: float = Field(ge=0, le=1e15, allow_inf_nan=False)
    buy_price: float = Field(ge=0, le=1e15, allow_inf_nan=False)


Portfolio = RootModel[Annotated[list[Holding], Field(max_length=MAX_PORTFOLIO_HOLDINGS)]]


class NeonServices:
    def __init__(self, env: dict[str, str]):
        self.database_url = env["DATABASE_URL"]
        auth_url = urlsplit(env["NEON_AUTH_BASE_URL"])
        self.issuer = f"{auth_url.scheme}://{auth_url.netloc}"
        self.jwks = jwt.PyJWKClient(env["NEON_AUTH_JWKS_URL"], timeout=5)
        s3 = boto3.client(
            "s3",
            endpoint_url=env["AWS_ENDPOINT_URL_S3"],
            region_name=env["AWS_REGION"],
            aws_access_key_id=env["AWS_ACCESS_KEY_ID"],
            aws_secret_access_key=env["AWS_SECRET_ACCESS_KEY"],
            config=Config(
                signature_version="s3v4",
                s3={"addressing_style": "path"},
                request_checksum_calculation="when_required",
                response_checksum_validation="when_required",
                connect_timeout=5,
                read_timeout=10,
                retries={"total_max_attempts": 2},
            ),
        )
        self.storage = S3ObjectStorage(s3, PORTFOLIO_BUCKET)
        self.rag = None
        if os.getenv("RAG_ENABLED", "").lower() in {"1", "true"}:
            from app.rag.service import RagService

            self.rag = RagService(self._connect)
        self.artifacts = ArtifactService(self._connect, self.storage, self.rag)
        self.chat_memory = ChatMemory(self._connect)

    @classmethod
    def from_env(cls):
        root = Path(__file__).resolve().parents[2]
        env_file = root / ".env"
        load_dotenv(env_file if env_file.is_file() else root / ".env.local")
        load_dotenv(root / "backend" / ".env")
        required = (
            "DATABASE_URL",
            "NEON_AUTH_BASE_URL",
            "NEON_AUTH_JWKS_URL",
            "AWS_ENDPOINT_URL_S3",
            "AWS_REGION",
            "AWS_ACCESS_KEY_ID",
            "AWS_SECRET_ACCESS_KEY",
        )
        env = {name: os.getenv(name, "") for name in required}
        if not any(env[name] for name in required[:4]):
            return None
        missing = [name for name, value in env.items() if not value]
        if missing:
            raise RuntimeError(f"Incomplete Neon environment. Missing {', '.join(missing)}")
        return cls(env)

    def user_id(self, authorization: HTTPAuthorizationCredentials | None) -> str:
        unauthorized = HTTPException(
            status_code=401, detail="Sign in to continue.", headers={"WWW-Authenticate": "Bearer"}
        )
        if authorization is None:
            raise unauthorized
        try:
            key = self.jwks.get_signing_key_from_jwt(authorization.credentials)
            claims = jwt.decode(
                authorization.credentials,
                key.key,
                algorithms=["EdDSA"],
                issuer=self.issuer,
                options={"require": ["exp", "sub", "email"], "verify_aud": False},
                leeway=5,
            )
        except jwt.PyJWKClientConnectionError as exc:
            raise HTTPException(503, "Sign-in verification is temporarily unavailable.") from exc
        except jwt.PyJWTError as exc:
            logger.debug("Neon token verification failed (%s)", type(exc).__name__)
            raise unauthorized from exc
        if not claims["sub"] or not claims["email"] or claims.get("role") in {"anon", "anonymous"}:
            raise unauthorized
        return claims["sub"]

    def _connect(self):
        return psycopg.connect(self.database_url, connect_timeout=10, prepare_threshold=None)

    def read_portfolio(self, user_id: str) -> Portfolio | None:
        try:
            with self._connect() as conn:
                row = conn.execute(
                    "SELECT object_key FROM public.z_profiler_portfolios WHERE user_id = %s",
                    (user_id,),
                ).fetchone()
            if row is None:
                return None
            data = self.storage.get_bytes(row[0], max_bytes=MAX_PORTFOLIO_BYTES)
            return Portfolio.model_validate_json(data)
        except (psycopg.Error, BotoCoreError, ClientError, ValidationError, ValueError) as exc:
            logger.warning("Portfolio read failed (%s)", type(exc).__name__)
            raise HTTPException(503, "Portfolio is temporarily unavailable.") from exc

    def save_portfolio(self, user_id: str, portfolio: Portfolio) -> None:
        body = portfolio.model_dump_json().encode()
        owner = sha256(user_id.encode()).hexdigest()
        key = f"portfolios/{owner}/{sha256(body).hexdigest()}.json"
        try:
            self.storage.put_bytes(key, body, content_type="application/json")
            # Publish the new version only after the object write succeeds.
            with self._connect() as conn:
                conn.execute(
                    """
                    INSERT INTO public.z_profiler_portfolios (user_id, object_key)
                    VALUES (%s, %s)
                    ON CONFLICT (user_id) DO UPDATE SET object_key = EXCLUDED.object_key
                    """,
                    (user_id, key),
                )
        except (psycopg.Error, BotoCoreError, ClientError) as exc:
            logger.warning("Portfolio import failed (%s)", type(exc).__name__)
            raise HTTPException(503, "Portfolio could not be saved. Try again.") from exc


if __name__ == "__main__":
    neon = NeonServices.from_env()
    direct_url = os.getenv("DATABASE_URL_UNPOOLED")
    if neon is None or not direct_url:
        raise SystemExit("Run Neon deploy to obtain DATABASE_URL_UNPOOLED before migrating.")
    try:
        with psycopg.connect(direct_url, connect_timeout=10) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS public.z_profiler_portfolios (
                    user_id text PRIMARY KEY,
                    object_key text NOT NULL
                )
            """)
            apply_artifact_schema(conn)
            apply_chat_memory_schema(conn)
            if neon.rag is not None:
                from app.rag.service import apply_rag_schema

                apply_rag_schema(conn)
    except psycopg.Error as exc:
        raise SystemExit(f"Postgres schema migration failed ({type(exc).__name__}).") from None
    print("Postgres portfolio, artifact, and chat memory schemas are ready.")
    if neon.rag is not None:
        print("Postgres document search schema is ready.")
