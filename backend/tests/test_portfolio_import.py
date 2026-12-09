import base64
import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import Mock

import jwt
import pytest
from botocore.exceptions import ClientError
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient

from app.neon import MAX_PORTFOLIO_BYTES, NeonServices

CSV_HEADER = b'"Instrument","Qty.","Avg. cost","LTP",""\r\n'


@pytest.fixture
def portfolio_api(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "nvidia")
    monkeypatch.setenv("LLM_MODEL", "test-model")
    monkeypatch.setenv("LLM_API_KEY", "test-key")
    from app import main

    services = NeonServices({
        "DATABASE_URL": "postgresql://example.invalid/db",
        "NEON_AUTH_BASE_URL": "https://auth.example.invalid/auth",
        "NEON_AUTH_JWKS_URL": "https://auth.example.invalid/jwks",
        "AWS_ENDPOINT_URL_S3": "https://storage.example.invalid",
        "AWS_REGION": "us-east-2",
        "AWS_ACCESS_KEY_ID": "test-access",
        "AWS_SECRET_ACCESS_KEY": "test-secret",
    })
    key = Ed25519PrivateKey.generate()
    monkeypatch.setattr(
        services.jwks, "get_signing_key_from_jwt", lambda _: SimpleNamespace(key=key.public_key())
    )
    token = jwt.encode(
        {
            "iss": services.issuer,
            "sub": "test-user",
            "email": "test@example.invalid",
            "exp": datetime.now(timezone.utc) + timedelta(minutes=5),
        },
        key,
        algorithm="EdDSA",
    )
    monkeypatch.setattr(main, "neon", services)
    return TestClient(main.app), {"Authorization": f"Bearer {token}"}, services


def test_zerodha_upload_uses_existing_portfolio_save(portfolio_api, monkeypatch):
    client, auth, services = portfolio_api
    save = Mock()
    monkeypatch.setattr(services, "save_portfolio", save)
    data = b'\xef\xbb\xbf' + CSV_HEADER + (
        b'"m&m",2,3267.73,3133.3,""\r\n"500325",10,245.50,240,""\r\n'
    )
    response = client.post(
        "/portfolio/import", headers=auth, files={"file": ("holdings.csv", data, "text/csv")}
    )
    assert response.status_code == 204, response.text
    user_id, portfolio = save.call_args.args
    assert user_id == "test-user"
    assert portfolio.model_dump() == [
        {"ticker": "M&M.NS", "quantity": 2, "buy_price": 3267.73},
        {"ticker": "500325.BO", "quantity": 10, "buy_price": 245.5},
    ]

    response = client.put(
        "/portfolio",
        headers=auth,
        json=[{"ticker": "TCS.NS", "quantity": 1, "buy_price": 123}],
    )
    assert response.status_code == 204
    assert save.call_args.args[1].model_dump()[0]["ticker"] == "TCS.NS"


@pytest.mark.parametrize(
    ("data", "status", "message"),
    [
        (b"Ticker,Shares\r\nTCS,2\r\n", 422, "Instrument, Qty., and Avg. cost"),
        (CSV_HEADER + b"M&M,2,NaN,10,\r\n", 422, "CSV row 2"),
        (CSV_HEADER + b"TCS,1,0,10,\r\n" * 501, 422, "up to 500"),
        (b"x" * (MAX_PORTFOLIO_BYTES + 1), 413, "256 KiB"),
        (b"x" * (MAX_PORTFOLIO_BYTES + 8192), 413, "256 KiB"),
    ],
)
def test_rejected_import_preserves_portfolio(portfolio_api, monkeypatch, data, status, message):
    client, auth, services = portfolio_api
    save = Mock()
    monkeypatch.setattr(services, "save_portfolio", save)
    response = client.post(
        "/portfolio/import", headers=auth, files={"file": ("holdings.csv", data, "text/csv")}
    )
    assert response.status_code == status, response.text
    assert message in response.json()["detail"]
    save.assert_not_called()


def test_upload_requires_sign_in(portfolio_api, monkeypatch):
    client, _, services = portfolio_api
    save = Mock()
    monkeypatch.setattr(services, "save_portfolio", save)
    response = client.post(
        "/portfolio/import", files={"file": ("holdings.csv", CSV_HEADER, "text/csv")}
    )
    assert response.status_code == 401
    save.assert_not_called()


def test_failed_storage_write_leaves_active_reference_alone(portfolio_api, monkeypatch):
    client, auth, services = portfolio_api
    storage_error = ClientError({"Error": {"Code": "ServiceUnavailable"}}, "PutObject")
    put = Mock(side_effect=storage_error)
    connect = Mock()
    monkeypatch.setattr(services.storage.s3, "put_object", put)
    monkeypatch.setattr(services, "_connect", connect)
    response = client.post(
        "/portfolio/import",
        headers=auth,
        files={"file": ("holdings.csv", CSV_HEADER + b"TCS,2,1200,1300,\r\n", "text/csv")},
    )
    assert response.status_code == 503
    assert json.loads(put.call_args.kwargs["Body"]) == [
        {"ticker": "TCS.NS", "quantity": 2, "buy_price": 1200}
    ]
    assert put.call_args.kwargs["Bucket"] == "uploads"
    connect.assert_not_called()


def test_presigned_upload_has_form_fields_and_policy_limits(portfolio_api):
    _, _, services = portfolio_api
    post = services.storage.presign_upload(
        "portfolios/test/example.csv", content_type="text/csv", max_bytes=MAX_PORTFOLIO_BYTES
    )
    assert post["url"] == "https://storage.example.invalid/uploads"
    assert post["fields"]["key"] == "portfolios/test/example.csv"
    assert post["fields"]["Content-Type"] == "text/csv"
    policy = json.loads(base64.b64decode(post["fields"]["policy"]))
    assert ["content-length-range", 1, MAX_PORTFOLIO_BYTES] in policy["conditions"]
