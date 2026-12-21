import json
import logging
import os
import time
from contextlib import asynccontextmanager
from typing import Optional

import httpx
from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response, status
from fastapi.responses import HTMLResponse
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
MOCK_BANK_URL = os.getenv("MOCK_BANK_URL", "http://mock-bank.fintech.svc.cluster.local:8002")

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


DEMO_UI_HTML = """<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>FinTech Payment Aggregator — Live Demo</title>
<style>
  * { box-sizing: border-box; margin: 0; padding: 0; }
  body { background: #090b10; color: #f1f5f9; font-family: -apple-system, BlinkMacSystemFont, "Inter", sans-serif; padding: 28px; }
  .wrap { max-width: 1080px; margin: 0 auto; }
  h1 { font-size: 26px; font-weight: 800; letter-spacing: .5px; }
  h1 span { color: #ff3358; }
  .sub { color: #94a3b8; margin-top: 6px; font-size: 14px; }
  .grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr)); gap: 14px; margin: 24px 0; }
  button { cursor: pointer; border: 1px solid #ff3358; background: #19121a; color: #fff; padding: 14px 16px; border-radius: 10px; font-size: 14px; font-weight: 700; transition: .15s; text-align: left; }
  button:hover { background: #ff3358; }
  button.green { border-color: #3ddc97; background: #10211c; }
  button.green:hover { background: #059669; }
  button.purple { border-color: #a35bff; background: #1b1426; }
  button.purple:hover { background: #7c3aed; }
  button small { display: block; font-weight: 400; color: #cbd5e1; margin-top: 4px; font-size: 11.5px; }
  .log { background: #121521; border: 1px solid #262b40; border-radius: 10px; padding: 14px; font-family: monospace; font-size: 13px; color: #3ddc97; min-height: 48px; margin-bottom: 20px; white-space: pre-wrap; }
  table { width: 100%; border-collapse: collapse; background: #121521; border-radius: 10px; overflow: hidden; border: 1px solid #262b40; }
  th, td { padding: 10px 14px; text-align: left; border-bottom: 1px solid #1e2438; font-size: 13px; }
  th { background: #181c2b; color: #94a3b8; font-weight: 600; }
  .badge { padding: 3px 9px; border-radius: 99px; font-size: 11px; font-weight: 700; }
  .SUCCESS { background: #122b22; color: #3ddc97; }
  .PENDING { background: #2c1e10; color: #fbbf24; }
  .FAILED { background: #2b121a; color: #ff5c7a; }
</style>
</head>
<body>
<div class="wrap">
  <h1>FinTech <span>Payment Aggregator</span> — Live Control Panel</h1>
  <p class="sub">Kubernetes HA (2 nodes) · PostgreSQL 17 HA · Apache Kafka · DevSecOps Jenkins · Prometheus/Grafana/Loki</p>

  <div class="grid">
    <button class="green" onclick="sendOne()">💳 Оплатить 1000 ₽<small>Отправит 1 платёж (PENDING → SUCCESS)</small></button>
    <button class="purple" onclick="doubleSpend()">🛡️ Тест двойного списания (×10)<small>10 запросов с одним Idempotency-Key</small></button>
    <button onclick="loadBurst()">🔥 Спам нагрузки (100 платежей)<small>Поднимет RPS и нагрузку в Grafana</small></button>
    <button onclick="toggleBank('break')">💥 Сломать внешний банк<small>Платежи пойдут в буфер Kafka (retry)</small></button>
    <button class="green" onclick="toggleBank('fix')">✅ Починить внешний банк<small>Kafka сама допроведёт зависшие платежи</small></button>
  </div>

  <div id="log" class="log">Готово к работе. Нажми любую кнопку выше и смотри графики в Grafana!</div>

  <table>
    <thead><tr><th>TX ID</th><th>Idempotency-Key</th><th>Сумма</th><th>Магазин</th><th>Статус</th><th>Попыток</th></tr></thead>
    <tbody id="rows"></tbody>
  </table>
</div>
<script>
const logEl = document.getElementById('log');
function setLog(msg) { logEl.textContent = new Date().toLocaleTimeString() + ' — ' + msg; }

async function sendOne() {
  const key = 'ui-' + Math.random().toString(36).slice(2, 10);
  const r = await fetch('/pay', {
    method: 'POST',
    headers: {'Content-Type': 'application/json', 'Idempotency-Key': key},
    body: JSON.stringify({amount: 1000, currency: 'RUB', merchant: 'demo-ui'})
  });
  const d = await r.json();
  setLog(`Платёж принят! tx_id=${d.tx_id} | status=${d.status} | duplicate=${d.duplicate}`);
  refresh();
}

async function doubleSpend() {
  const key = 'dup-' + Math.random().toString(36).slice(2, 10);
  setLog(`Шлю 10 одинаковых платежей одновременно с Idempotency-Key="${key}"...`);
  const res = await Promise.all(Array.from({length: 10}, () =>
    fetch('/pay', {
      method: 'POST',
      headers: {'Content-Type': 'application/json', 'Idempotency-Key': key},
      body: JSON.stringify({amount: 5000, currency: 'RUB', merchant: 'double-spend-ui'})
    }).then(r => r.json())
  ));
  const unique = new Set(res.map(x => x.tx_id)).size;
  const blocked = res.filter(x => x.duplicate).length;
  setLog(`ГОТОВО! Уникальных списаний в БД: ${unique} | Заблокировано дублей: ${blocked} (смотри Double Spends Blocked в Grafana!)`);
  refresh();
}

async function loadBurst() {
  setLog('Запускаю 100 платежей на кластер (смотри RPS и 5xx=0% в Grafana)...');
  let ok = 0, err = 0;
  const t0 = performance.now();
  const tasks = Array.from({length: 100}, (_, i) =>
    fetch('/pay', {
      method: 'POST',
      headers: {'Content-Type': 'application/json', 'Idempotency-Key': 'burst-' + Date.now() + '-' + i},
      body: JSON.stringify({amount: 100 + i * 10, currency: 'RUB', merchant: 'load-ui'})
    }).then(r => { if (r.ok) ok++; else err++; }).catch(() => err++)
  );
  await Promise.all(tasks);
  const sec = ((performance.now() - t0) / 1000).toFixed(2);
  setLog(`Нагрузка завершена за ${sec}s! Успешно (2xx): ${ok} | Ошибок (5xx): ${err}`);
  refresh();
}

async function toggleBank(action) {
  const r = await fetch('/demo/' + action + '-bank', {method: 'POST'});
  const d = await r.json();
  setLog(action === 'break'
    ? '💥 Внешний банк СЛОМАН (503)! Теперь жми «Оплатить» или «Спам» — платежи пойдут в Kafka (payments.retry)!'
    : '✅ Внешний банк ПОЧИНЕН! Воркеры сейчас заберут все PENDING-платежи из Kafka и доведут до SUCCESS!');
  refresh();
}

async function refresh() {
  try {
    const r = await fetch('/payments?limit=15');
    const d = await r.json();
    document.getElementById('rows').innerHTML = d.items.map(x => `
      <tr>
        <td><code>${x.tx_id.slice(0, 8)}...</code></td>
        <td><code>${x.idempotency_key}</code></td>
        <td><b>${x.amount} ${x.currency}</b></td>
        <td>${x.merchant}</td>
        <td><span class="badge ${x.status}">${x.status}</span></td>
        <td>${x.attempts}</td>
      </tr>`).join('');
  } catch (e) {}
}
refresh();
setInterval(refresh, 2000);
</script>
</body>
</html>
"""


@app.get("/", response_class=HTMLResponse)
def demo_ui():
    return DEMO_UI_HTML


@app.post("/demo/break-bank")
def demo_break_bank():
    with httpx.Client(timeout=3.0) as client:
        return client.post(f"{MOCK_BANK_URL}/admin/break").json()


@app.post("/demo/fix-bank")
def demo_fix_bank():
    with httpx.Client(timeout=3.0) as client:
        return client.post(f"{MOCK_BANK_URL}/admin/fix").json()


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
