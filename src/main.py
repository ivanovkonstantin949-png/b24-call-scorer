import logging
import asyncio
from fastapi import FastAPI, Request, HTTPException, BackgroundTasks
from pydantic import BaseModel
from processor import process_deal
from b24_client import get_deals_by_period
import config
import time

_recent_deals = {}
WEBHOOK_DEDUP_SEC = 120

logging.basicConfig(level=config.LOG_LEVEL)
log = logging.getLogger(__name__)

app = FastAPI(title="B24 Call Scorer")


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.post("/webhook/b24")
async def b24_webhook(request: Request, background: BackgroundTasks):
    """Входящий вебхук от Б24 при создании/обновлении сделки."""
    try:
        body = await request.form()
    except Exception:
        body = {}

    # Валидация application_token исходящего вебхука Б24
    if config.B24_WEBHOOK_SECRET:
        token = body.get("application_token") or body.get("auth[application_token]")
        if token != config.B24_WEBHOOK_SECRET:
            log.warning("webhook: неверный application_token")
            raise HTTPException(status_code=401, detail="invalid application_token")

    deal_id = body.get("data[FIELDS][ID]") or body.get("DEAL_ID")
    if not deal_id:
        raise HTTPException(status_code=400, detail="deal_id not found in payload")

    # Дебаунс: Б24 шлёт onCrmDealUpdate по нескольку раз на одно изменение —
    # схлопываем повторы по сделке в окне WEBHOOK_DEDUP_SEC, чтобы не плодить дубли и не жечь GPT
    now = time.monotonic()
    last = _recent_deals.get(str(deal_id), 0.0)
    if now - last < WEBHOOK_DEDUP_SEC:
        log.info("webhook: deal %s дебаунс (повтор за %ss)", deal_id, WEBHOOK_DEDUP_SEC)
        return {"deal_id": deal_id, "status": "debounced"}
    _recent_deals[str(deal_id)] = now

    log.info("webhook: deal_id=%s", deal_id)
    background.add_task(_score_and_log, str(deal_id))
    return {"deal_id": deal_id, "status": "queued"}


@app.get("/score/deal/{deal_id}")
async def score_deal(deal_id: str):
    """Ручная оценка одной сделки по ID."""
    try:
        result = await process_deal(deal_id)
    except RuntimeError as e:
        raise HTTPException(status_code=500, detail=str(e))
    return result


class BatchRequest(BaseModel):
    deal_ids: list[str]


@app.post("/score/batch")
async def score_batch(req: BatchRequest):
    """Оценка списка сделок по ID."""
    results = []
    for deal_id in req.deal_ids:
        try:
            r = await process_deal(deal_id)
            results.append({
                "deal_id": deal_id,
                "briefing_pct": r["briefing"]["total_pct"] if r.get("briefing") else None,
                "kp_pct": r["kp"]["total_pct"] if r.get("kp") else None,
            })
        except Exception as e:
            log.error("batch: deal %s error: %s", deal_id, e)
            results.append({"deal_id": deal_id, "error": str(e)})
    return {"results": results, "processed": len(results)}


class PeriodRequest(BaseModel):
    date_from: str
    date_to: str


@app.post("/score/period")
async def score_period(req: PeriodRequest):
    """Оценка всех сделок за период (YYYY-MM-DD)."""
    try:
        deals = await get_deals_by_period(req.date_from, req.date_to)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Б24 список сделок: {e}")

    results = []
    errors = 0
    for deal in deals:
        deal_id = str(deal["ID"])
        try:
            r = await process_deal(deal_id)
            results.append({
                "deal_id": deal_id,
                "title": deal.get("TITLE"),
                "briefing_pct": r["briefing"]["total_pct"] if r.get("briefing") else None,
                "kp_pct": r["kp"]["total_pct"] if r.get("kp") else None,
            })
        except Exception as e:
            log.error("period: deal %s error: %s", deal_id, e)
            errors += 1
            results.append({"deal_id": deal_id, "error": str(e)})

    return {"processed": len(results), "errors": errors, "results": results}


async def _score_and_log(deal_id: str):
    try:
        result = await process_deal(deal_id)
        log.info("bg scored deal %s: briefing=%s kp=%s",
                 deal_id,
                 result.get("briefing", {}).get("total_pct") if result.get("briefing") else None,
                 result.get("kp", {}).get("total_pct") if result.get("kp") else None)
    except Exception as e:
        log.error("bg error deal %s: %s", deal_id, e)
