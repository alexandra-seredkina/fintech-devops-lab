from datetime import datetime, timezone
import json
import logging
import os
import signal
import time

import httpx
from kafka import KafkaConsumer, KafkaProducer
from prometheus_client import Counter, start_http_server
from sqlalchemy import create_engine, text

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"),
    format="%(asctime)s %(levelname)s [payment-worker] %(message)s",
)
logger = logging.getLogger("payment-worker")

DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "postgresql+psycopg2://fintech:fintech@postgres:5432/fintech",
)
KAFKA_BOOTSTRAP_SERVERS = os.getenv("KAFKA_BOOTSTRAP_SERVERS", "kafka:9092")
TOPIC_CREATED = os.getenv("KAFKA_TOPIC_CREATED", "payments.created")
TOPIC_RETRY = os.getenv("KAFKA_TOPIC_RETRY", "payments.retry")
TOPIC_DLQ = os.getenv("KAFKA_TOPIC_DLQ", "payments.dlq")
CONSUMER_GROUP = os.getenv("KAFKA_CONSUMER_GROUP", "payment-workers")
MOCK_BANK_URL = os.getenv("MOCK_BANK_URL", "http://mock-bank:8002")
MAX_RETRIES = int(os.getenv("MAX_RETRIES", "5"))
RETRY_BASE_DELAY = float(os.getenv("RETRY_BASE_DELAY", "3.0"))
METRICS_PORT = int(os.getenv("METRICS_PORT", "8001"))

PROCESSED_COUNTER = Counter(
    "payment_worker_processed_total",
    "Total payments processed by worker",
    ["outcome"],
)

engine = create_engine(DATABASE_URL, pool_pre_ping=True)
running = True


def handle_shutdown(signum, _frame):
    global running
    logger.info("Received signal %s, finishing current payment before exit...", signum)
    running = False


signal.signal(signal.SIGTERM, handle_shutdown)
signal.signal(signal.SIGINT, handle_shutdown)


def update_payment_status(
    tx_id: str, new_status: str, attempts: int, error_reason: str | None = None
) -> None:
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                UPDATE payments
                SET status = :status,
                    attempts = :attempts,
                    error_reason = :error_reason,
                    updated_at = :updated_at
                WHERE id = :tx_id
                """
            ),
            {
                "tx_id": tx_id,
                "status": new_status,
                "attempts": attempts,
                "error_reason": error_reason,
                "updated_at": datetime.now(timezone.utc),
            },
        )


def call_bank(event: dict) -> tuple[bool, str | None]:
    try:
        with httpx.Client(timeout=3.0) as client:
            resp = client.post(
                f"{MOCK_BANK_URL}/charge",
                json={
                    "tx_id": event["tx_id"],
                    "amount": event["amount"],
                    "currency": event["currency"],
                    "merchant": event["merchant"],
                },
            )
            if resp.status_code == 200:
                return True, None
            return False, f"Bank HTTP {resp.status_code}: {resp.text[:200]}"
    except Exception as exc:
        return False, f"Bank connection error: {exc}"


def process_event(event: dict, producer: KafkaProducer) -> None:
    tx_id = event["tx_id"]
    attempt = int(event.get("attempt", 0)) + 1

    not_before = float(event.get("not_before", 0))
    now = time.time()
    if not_before > now and running:
        sleep_sec = min(not_before - now, 10.0)
        time.sleep(sleep_sec)

    ok, err = call_bank(event)
    if ok:
        update_payment_status(tx_id, "SUCCESS", attempt, None)
        PROCESSED_COUNTER.labels(outcome="success").inc()
        logger.info("Payment SUCCESS tx_id=%s attempt=%d", tx_id, attempt)
        return

    logger.warning("Payment failed tx_id=%s attempt=%d reason=%s", tx_id, attempt, err)
    if attempt < MAX_RETRIES:
        delay = min(RETRY_BASE_DELAY * attempt, 15.0)
        retry_event = {
            **event,
            "attempt": attempt,
            "last_error": err,
            "not_before": time.time() + delay,
        }
        update_payment_status(tx_id, "PENDING", attempt, err)
        producer.send(TOPIC_RETRY, value=retry_event).get(timeout=5)
        PROCESSED_COUNTER.labels(outcome="retry").inc()
        logger.info("Scheduled retry tx_id=%s -> %s (delay=%.1fs)", tx_id, TOPIC_RETRY, delay)
    else:
        dlq_event = {**event, "attempt": attempt, "last_error": err}
        update_payment_status(tx_id, "FAILED", attempt, err)
        producer.send(TOPIC_DLQ, value=dlq_event).get(timeout=5)
        PROCESSED_COUNTER.labels(outcome="dlq").inc()
        logger.error("Payment moved to DLQ tx_id=%s after %d attempts", tx_id, attempt)


def connect_kafka() -> tuple[KafkaConsumer, KafkaProducer]:
    servers = KAFKA_BOOTSTRAP_SERVERS.split(",")
    while running:
        try:
            consumer = KafkaConsumer(
                TOPIC_CREATED,
                TOPIC_RETRY,
                bootstrap_servers=servers,
                group_id=CONSUMER_GROUP,
                auto_offset_reset="earliest",
                enable_auto_commit=False,
                value_deserializer=lambda v: json.loads(v.decode("utf-8")),
                consumer_timeout_ms=1000,
            )
            producer = KafkaProducer(
                bootstrap_servers=servers,
                value_serializer=lambda v: json.dumps(v).encode("utf-8"),
                acks="all",
                retries=3,
            )
            logger.info("Connected to Kafka at %s", KAFKA_BOOTSTRAP_SERVERS)
            return consumer, producer
        except Exception as exc:
            logger.warning("Waiting for Kafka (%s)...", exc)
            time.sleep(3)
    raise SystemExit(0)


def main() -> None:
    start_http_server(METRICS_PORT)
    logger.info("Metrics server listening on :%d", METRICS_PORT)
    consumer, producer = connect_kafka()

    try:
        while running:
            records = consumer.poll(timeout_ms=1000, max_records=10)
            for _tp, messages in records.items():
                for msg in messages:
                    if not running:
                        break
                    process_event(msg.value, producer)
                consumer.commit()
    finally:
        logger.info("Shutting down worker cleanly...")
        producer.flush(timeout=10)
        producer.close(timeout=10)
        consumer.close()
        engine.dispose()


if __name__ == "__main__":
    main()
