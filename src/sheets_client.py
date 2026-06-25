from datetime import datetime
from google.oauth2 import service_account
from googleapiclient.discovery import build
from config import GOOGLE_SA_JSON, GSHEET_ID_BRIEFING, GSHEET_ID_KP

SCOPES = ["https://www.googleapis.com/auth/spreadsheets"]

# Кол-во мета-колонок до начала критериев (определено по структуре листов)
BRIEFING_META_COLS = 12   # A-L мета, с M — критерии
KP_META_COLS = 6          # A-F мета, с G — критерии


def _svc():
    creds = service_account.Credentials.from_service_account_file(GOOGLE_SA_JSON, scopes=SCOPES)
    return build("sheets", "v4", credentials=creds)


def write_briefing_score(deal_id: str, deal_title: str, manager: str, result: dict) -> None:
    """Добавляет/обновляет строку оценки брифинга в листе ЧЛ Общий (upsert по deal_title в кол. A)."""
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    # A: домен/идентификатор сделки, D: ФИО МОП, E: дата оценки (см. DESIGN_DOC)
    meta = [deal_title, "", "", manager, now, "", "", "", "", "", "", ""]  # 12 cols A-L
    scores = [s["score"] for s in result.get("scores", [])]
    row = meta + scores
    _upsert(GSHEET_ID_BRIEFING, "ЧЛ Общий", "A", deal_title, row)


def write_kp_score(deal_id: str, deal_title: str, deal_url: str, manager: str, result: dict) -> None:
    """Добавляет/обновляет строку оценки КП в листе ЧЛ КП (upsert по deal_title в кол. B)."""
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    meta = ["", deal_title, deal_url, now, "", manager]  # 6 cols A-F
    scores = [s["score"] for s in result.get("scores", [])]
    row = meta + scores
    _upsert(GSHEET_ID_KP, "ЧЛ КП", "B", deal_title, row)


def _find_row(svc, sheet_id: str, tab: str, key_col: str, key_value: str):
    """Возвращает 1-based номер строки, где в key_col стоит key_value, иначе None."""
    if not key_value:
        return None
    resp = svc.spreadsheets().values().get(
        spreadsheetId=sheet_id, range=f"{tab}!{key_col}:{key_col}"
    ).execute()
    vals = resp.get("values", [])
    target = key_value.strip()
    for idx, cell in enumerate(vals):
        if cell and cell[0].strip() == target:
            return idx + 1
    return None


def _upsert(sheet_id: str, tab: str, key_col: str, key_value: str, row: list) -> None:
    """Если строка с key_value уже есть — обновляет её, иначе добавляет новую (без дублей)."""
    svc = _svc()
    try:
        rownum = _find_row(svc, sheet_id, tab, key_col, key_value)
        if rownum:
            svc.spreadsheets().values().update(
                spreadsheetId=sheet_id,
                range=f"{tab}!A{rownum}",
                valueInputOption="RAW",
                body={"values": [row]},
            ).execute()
        else:
            svc.spreadsheets().values().append(
                spreadsheetId=sheet_id,
                range=f"{tab}!A1",
                valueInputOption="RAW",
                insertDataOption="INSERT_ROWS",
                body={"values": [row]},
            ).execute()
    except Exception as e:
        raise RuntimeError(f"Sheets upsert to {sheet_id}/{tab} failed: {e}") from e


def _append(sheet_id: str, tab: str, row: list) -> None:
    svc = _svc()
    try:
        svc.spreadsheets().values().append(
            spreadsheetId=sheet_id,
            range=f"{tab}!A1",
            valueInputOption="RAW",
            insertDataOption="INSERT_ROWS",
            body={"values": [row]},
        ).execute()
    except Exception as e:
        raise RuntimeError(f"Sheets append to {sheet_id}/{tab} failed: {e}") from e
