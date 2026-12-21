import asyncio
import logging
import uuid

from fastapi import FastAPI, HTTPException, status
from pydantic import BaseModel

logging.basicConfig(
    level="INFO",
    format="%(asctime)s %(levelname)s [mock-bank] %(message)s",
)
logger = logging.getLogger("mock-bank")

app = FastAPI(title="Mock External Bank Gateway", version="1.0.0")

state = {
    "broken": False,
    "delay_ms": 50,
    "processed": 0,
    "rejected": 0,
}


class ChargeRequest(BaseModel):
    tx_id: str
    amount: float
    currency: str
    merchant: str


class AdminConfig(BaseModel):
    delay_ms: int = 50


@app.get("/health")
def health():
    return {"status": "ok", "bank_broken": state["broken"]}


@app.get("/admin/status")
def admin_status():
    return state


@app.post("/admin/break")
def admin_break():
    state["broken"] = True
    logger.warning("MOCK BANK BROKEN manually via /admin/break")
    return {"message": "Bank is now DOWN (returning 503)", **state}


@app.post("/admin/fix")
def admin_fix(cfg: AdminConfig | None = None):
    state["broken"] = False
    if cfg is not None:
        state["delay_ms"] = max(0, cfg.delay_ms)
    logger.info("MOCK BANK RECOVERED via /admin/fix")
    return {"message": "Bank is now UP", **state}


@app.post("/charge")
async def charge(payload: ChargeRequest):
    if state["delay_ms"] > 0:
        await asyncio.sleep(state["delay_ms"] / 1000.0)

    if state["broken"]:
        state["rejected"] += 1
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="External bank gateway is temporarily unavailable",
        )

    state["processed"] += 1
    return {
        "approved": True,
        "tx_id": payload.tx_id,
        "bank_ref": f"BNK-{uuid.uuid4().hex[:10].upper()}",
    }
