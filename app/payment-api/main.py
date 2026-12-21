import json
import logging
import os
import time
from contextlib import asynccontextmanager
from typing import Optional

from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response, status
from kafka import KafkaProducer
from models import Payment
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest
from pydantic import BaseModel, Field
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"),
    format="%(asctime)s %(levelname)s [payment-api] %(message)s",
)
logger = logging.getLogger("payment-api")

DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "postgresql+psycopg2://fintech:fintech@postgres:5432/fintech",
)
KAFKA_BOOTSTRAP_SERVERS = os.getenv("KAFKA_BOOTSTRAP_SERVERS", "kafka:9092")
KAFKA_TOPIC_CREATED = os.getenv("KAFKA_TOPIC_CREATED", "payments.created")
APP_VERSION = os.getenv("APP_VERSION", "1.0.0")
FAIL_READINESS = os.getenv("FAIL_READINESS", "false").lower() == "true"

_engine_kwargs: dict = {"pool_pre_ping": True}
if not DATABASE_URL.startswith("sqlite"):
    _engine_kwargs.update({"pool_size": 10, "max_overflow": 20})

engine = create_engine(DATABASE_URL, **_engine_kwargs)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

# Prometheus metrics
HTTP_REQUESTS = Counter(
    "payment_api_http_requests_total",
    "Total HTTP requests",
    ["method", "path", "status"],
)
HTTP_LATENCY = Histogram(
    "payment_api_http_request_duration_seconds",
    "HTTP request latency in seconds",
    ["method", "path"],
)
PAYMENTS_CREATED = Counter(
    "payment_api_payments_created_total",
    "Total unique payments accepted",
)
PAYMENTS_DUPLICATE = Counter(
    "payment_api_payments_duplicate_total",
    "Total duplicate payment requests blocked by Idempotency-Key",
)

producer: Optional[KafkaProducer] = None


def get_kafka_producer() -> Optional[KafkaProducer]:
    global producer
    if producer is None:
        try:
            producer = KafkaProducer(
                bootstrap_servers=KAFKA_BOOTSTRAP_SERVERS.split(","),
                value_serializer=lambda v: json.dumps(v).encode("utf-8"),
                acks="all",
                retries=3,
                request_timeout_ms=5000,
            )
            logger.info("Connected to Kafka at %s", KAFKA_BOOTSTRAP_SERVERS)
        except Exception as exc:
            logger.warning("Kafka unavailable on connect: %s", exc)
            return None
    return producer


@asynccontextmanager
async def lifespan(_app: FastAPI):
    logger.info("Starting payment-api version=%s", APP_VERSION)
    get_kafka_producer()
    yield
    logger.info("Graceful shutdown: flushing Kafka producer and closing DB pool")
    global producer
    if producer is not None:
        try:
            producer.flush(timeout=10)
            producer.close(timeout=10)
        except Exception as exc:
            logger.warning("Error closing Kafka producer: %s", exc)
        producer = None
    engine.dispose()


app = FastAPI(title="FinTech Payment API", version=APP_VERSION, lifespan=lifespan)


@app.middleware("http")
async def metrics_middleware(request: Request, call_next):
    start = time.perf_counter()
    response = await call_next(request)
    elapsed = time.perf_counter() - start
    path = request.url.path
    if path.startswith("/pay/"):
        path = "/pay/{tx_id}"
    HTTP_REQUESTS.labels(
        method=request.method, path=path, status=str(response.status_code)
    ).inc()
    HTTP_LATENCY.labels(method=request.method, path=path).observe(elapsed)
    return response


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


class PaymentRequest(BaseModel):
    amount: float = Field(..., gt=0, description="Payment amount > 0")
    currency: str = Field(default="RUB", min_length=3, max_length=10)
    merchant: str = Field(..., min_length=1, max_length=128)


@app.get("/health")
def health():
    return {"status": "ok", "version": APP_VERSION}


@app.get("/ready")
def ready(db: Session = Depends(get_db)):
    if FAIL_READINESS:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Readiness manually failed (FAIL_READINESS=true)",
        )
    try:
        db.execute(text("SELECT 1"))
    except Exception as exc:
        logger.error("DB readiness check failed: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database unavailable",
        ) from exc

    if get_kafka_producer() is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Kafka unavailable",
        )

    return {"status": "ready", "version": APP_VERSION}


@app.get("/metrics")
def metrics():
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.post("/pay", status_code=status.HTTP_202_ACCEPTED)
def create_payment(
    payload: PaymentRequest,
    idempotency_key: str = Header(..., alias="Idempotency-Key", min_length=1),
    db: Session = Depends(get_db),
):
    existing = (
        db.query(Payment).filter(Payment.idempotency_key == idempotency_key).first()
    )
    if existing:
        PAYMENTS_DUPLICATE.inc()
        logger.info(
            "Duplicate payment blocked idempotency_key=%s tx_id=%s",
            idempotency_key,
            existing.id,
        )
        result = existing.to_dict()
        result["duplicate"] = True
        return result

    payment = Payment(
        idempotency_key=idempotency_key,
        amount=payload.amount,
        currency=payload.currency.upper(),
        merchant=payload.merchant,
        status="PENDING",
    )
    db.add(payment)
    try:
        db.commit()
        db.refresh(payment)
    except IntegrityError:
        db.rollback()
        existing = (
            db.query(Payment).filter(Payment.idempotency_key == idempotency_key).first()
        )
        PAYMENTS_DUPLICATE.inc()
        logger.info(
            "Race-condition duplicate blocked idempotency_key=%s tx_id=%s",
            idempotency_key,
            existing.id,
        )
        result = existing.to_dict()
        result["duplicate"] = True
        return result

    kafka_prod = get_kafka_producer()
    if kafka_prod is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Kafka broker unavailable",
        )

    event = {
        "tx_id": payment.id,
        "idempotency_key": payment.idempotency_key,
        "amount": float(payment.amount),
        "currency": payment.currency,
        "merchant": payment.merchant,
        "attempt": 0,
    }
    kafka_prod.send(KAFKA_TOPIC_CREATED, value=event).get(timeout=5)
    PAYMENTS_CREATED.inc()
    logger.info("Payment accepted tx_id=%s amount=%s", payment.id, payment.amount)

    result = payment.to_dict()
    result["duplicate"] = False
    return result


@app.get("/pay/{tx_id}")
def get_payment(tx_id: str, db: Session = Depends(get_db)):
    payment = db.query(Payment).filter(Payment.id == tx_id).first()
    if not payment:
        raise HTTPException(status_code=404, detail="Payment not found")
    return payment.to_dict()


@app.get("/payments")
def list_payments(limit: int = 20, db: Session = Depends(get_db)):
    rows = (
        db.query(Payment)
        .order_by(Payment.created_at.desc())
        .limit(min(limit, 100))
        .all()
    )
    return {"count": len(rows), "items": [r.to_dict() for r in rows]}
