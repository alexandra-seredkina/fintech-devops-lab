import os
import sys
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

API_DIR = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "app", "payment-api")
)
if API_DIR not in sys.path:
    sys.path.insert(0, API_DIR)

os.environ["DATABASE_URL"] = "sqlite:///:memory:"

import main as api_main  # noqa: E402
from models import Base  # noqa: E402


@pytest.fixture()
def client(monkeypatch):
    test_engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSessionLocal = sessionmaker(
        autocommit=False, autoflush=False, bind=test_engine
    )
    Base.metadata.create_all(bind=test_engine)

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    fake_future = MagicMock()
    fake_future.get.return_value = None
    fake_producer = MagicMock()
    fake_producer.send.return_value = fake_future

    api_main.app.dependency_overrides[api_main.get_db] = override_get_db
    monkeypatch.setattr(api_main, "get_kafka_producer", lambda: fake_producer)

    with TestClient(api_main.app) as c:
        yield c, fake_producer

    api_main.app.dependency_overrides.clear()


def test_health(client):
    c, _ = client
    resp = c.get("/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"


def test_create_payment_and_idempotency(client):
    c, fake_producer = client
    headers = {"Idempotency-Key": "order-unique-123"}
    body = {"amount": 1500.50, "currency": "rub", "merchant": "demo-shop"}

    r1 = c.post("/pay", json=body, headers=headers)
    assert r1.status_code == 202
    data1 = r1.json()
    assert data1["status"] == "PENDING"
    assert data1["currency"] == "RUB"
    assert data1["duplicate"] is False
    assert fake_producer.send.call_count == 1

    # Second identical request must NOT create a duplicate payment
    r2 = c.post("/pay", json=body, headers=headers)
    assert r2.status_code == 202
    data2 = r2.json()
    assert data2["tx_id"] == data1["tx_id"]
    assert data2["duplicate"] is True
    assert fake_producer.send.call_count == 1

    # Fetch by tx_id
    r3 = c.get(f"/pay/{data1['tx_id']}")
    assert r3.status_code == 200
    assert r3.json()["tx_id"] == data1["tx_id"]


def test_invalid_payment_rejected(client):
    c, _ = client
    r_no_key = c.post("/pay", json={"amount": 100, "currency": "RUB", "merchant": "x"})
    assert r_no_key.status_code == 422

    r_neg = c.post(
        "/pay",
        json={"amount": -10, "currency": "RUB", "merchant": "x"},
        headers={"Idempotency-Key": "neg-1"},
    )
    assert r_neg.status_code == 422
