import httpx
from config import B24_OUTBOUND_HOOK


def _url(method: str) -> str:
    hook = B24_OUTBOUND_HOOK.rstrip("/")
    return f"{hook}/{method}"


async def get_deal(deal_id: str) -> dict:
    async with httpx.AsyncClient(timeout=30) as c:
        r = await c.get(_url("crm.deal.get"), params={"id": deal_id})
        r.raise_for_status()
        return r.json()["result"]


async def get_deals_by_period(date_from: str, date_to: str) -> list[dict]:
    async with httpx.AsyncClient(timeout=30) as c:
        r = await c.post(_url("crm.deal.list"), json={
            "filter": {">=DATE_CREATE": date_from, "<=DATE_CREATE": date_to},
            "select": ["ID", "TITLE", "DATE_CREATE", "ASSIGNED_BY_ID", "CONTACT_ID"],
        })
        r.raise_for_status()
        return r.json().get("result", [])


async def get_call_recording_brief(deal_id: str) -> str | None:
    async with httpx.AsyncClient(timeout=30) as c:
        r = await c.post(_url("voximplant.statistic.get"), json={
            "FILTER": {"CRM_ENTITY_ID": deal_id, "CRM_ENTITY_TYPE": "DEAL"},
            "ORDER": {"CALL_START_DATE": "DESC"},
        })
        r.raise_for_status()
        # voximplant.statistic.get возвращает result списком; URL записи = CALL_RECORD_URL
        result = r.json().get("result") or []
        if isinstance(result, dict):
            result = result.get("items", [])
        for item in result:
            url = item.get("CALL_RECORD_URL") or item.get("RECORD_URL")
            if url:
                return url
        return None


_user_name_cache: dict[str, str] = {}


async def get_user_name(user_id: str) -> str:
    """ASSIGNED_BY_ID → 'Имя Фамилия' (с кэшем). Пустой ввод/ошибка → исходный id."""
    if not user_id:
        return ""
    if user_id in _user_name_cache:
        return _user_name_cache[user_id]
    try:
        async with httpx.AsyncClient(timeout=30) as c:
            r = await c.get(_url("user.get"), params={"ID": user_id})
            r.raise_for_status()
            items = r.json().get("result", [])
            u = items[0] if items else {}
            name = " ".join(p for p in (u.get("NAME"), u.get("LAST_NAME")) if p).strip()
            name = name or str(user_id)
    except Exception:
        name = str(user_id)
    _user_name_cache[user_id] = name
    return name


async def set_deal_field(deal_id: str, fields: dict) -> None:
    async with httpx.AsyncClient(timeout=30) as c:
        r = await c.post(_url("crm.deal.update"), json={"id": deal_id, "fields": fields})
        r.raise_for_status()
