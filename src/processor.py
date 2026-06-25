"""
Два потока оценки на одну сделку:
  briefing — запись звонка из Б24 Телефонии → Whisper → briefing чек-лист
  kp       — транскрипт/аудио из Google Drive → kp чек-лист
"""
import logging
import re
from datetime import datetime

from b24_client import get_deal, get_call_recording_brief, set_deal_field, get_user_name
from drive_client import find_client_folder, find_kp_transcript, find_kp_audio, find_brief_audio, save_transcript_to_folder
from whisper_client import transcribe_bytes
from scorer import score_transcript, format_score_html, format_score_text
from sheets_client import write_briefing_score, write_kp_score

log = logging.getLogger(__name__)


async def process_deal(deal_id: str) -> dict:
    """Оценивает брифинг и КП для одной сделки."""
    try:
        deal = await get_deal(deal_id)
    except Exception as e:
        raise RuntimeError(f"Не удалось получить сделку {deal_id}: {e}") from e

    deal_title = deal.get("TITLE", deal_id)
    deal_url = f"https://{deal.get('ACCOUNT_ID', 'smirnov-marketing')}.bitrix24.ru/crm/deal/details/{deal_id}/"
    manager = await get_user_name(deal.get("ASSIGNED_BY_ID", ""))
    client_key = _extract_client_key(deal_title)

    briefing_result = await _process_briefing(deal_id, deal_title, manager, client_key)
    kp_result = await _process_kp(deal_id, deal_title, deal_url, manager, client_key)

    # Оценка в поле сделки Б24 (plain-text: string-поле не рендерит HTML)
    parts = []
    if briefing_result:
        parts.append(format_score_text(briefing_result, "briefing"))
    if kp_result:
        parts.append(format_score_text(kp_result, "kp"))
    if parts:
        combined_text = "\n\n".join(parts) + "\n\nДетали: таблицы ЧЛ Брифинг / ЧЛ КП"
        try:
            await set_deal_field(deal_id, {"UF_CRM_CALL_SCORE": combined_text})
        except Exception as e:
            log.error("deal %s: не обновилось поле Б24: %s", deal_id, e)

    return {
        "deal_id": deal_id,
        "deal_title": deal_title,
        "briefing": briefing_result,
        "kp": kp_result,
    }


async def _process_briefing(deal_id: str, deal_title: str, manager: str, client_key: str = "") -> dict | None:
    """Бриф: Б24 Телефония → Whisper; fallback на Drive если нет прав voximplant."""
    audio_bytes = None
    audio_name = "brief.mp3"
    folder_id = None

    # Пробуем Б24 Телефонию
    try:
        record_url = await get_call_recording_brief(deal_id)
        if record_url:
            import httpx
            async with httpx.AsyncClient(timeout=120) as c:
                resp = await c.get(record_url)
                resp.raise_for_status()
                audio_bytes = resp.content
    except Exception as e:
        log.warning("deal %s: Телефония Б24 недоступна (%s), пробуем Drive", deal_id, e)

    # Fallback: ищем в Drive по ключу клиента
    if not audio_bytes and client_key:
        try:
            folder_id = find_client_folder(client_key)
            if folder_id:
                result_drive = find_brief_audio(folder_id)
                if result_drive:
                    audio_bytes, audio_name = result_drive
        except Exception as e:
            log.warning("deal %s: Drive brief fallback error: %s", deal_id, e)

    if not audio_bytes:
        log.info("deal %s: нет записи брифа (ни Телефония, ни Drive)", deal_id)
        return None

    try:
        transcript = await transcribe_bytes(audio_bytes, filename=audio_name)
    except Exception as e:
        log.error("deal %s: Whisper ошибка (бриф): %s", deal_id, e)
        return None

    # Сохраняем авто-транскрипт обратно в Drive (как в КП-ветке)
    if folder_id:
        try:
            ts_filename = f"Транскрипт брифа (авто) {datetime.now().strftime('%Y-%m-%d')}.txt"
            save_transcript_to_folder(folder_id, transcript, ts_filename)
            log.info("deal %s: транскрипт брифа сохранён в Drive как %s", deal_id, ts_filename)
        except Exception as e:
            log.warning("deal %s: не сохранили транскрипт брифа: %s", deal_id, e)

    try:
        result = await score_transcript(transcript, "briefing")
    except Exception as e:
        log.error("deal %s: GPT ошибка (бриф): %s", deal_id, e)
        return None

    try:
        write_briefing_score(deal_id, deal_title, manager, result)
    except Exception as e:
        log.error("deal %s: Sheets ошибка (бриф): %s", deal_id, e)

    log.info("deal %s: бриф оценён — %s%%", deal_id, result.get("total_pct"))
    return result


async def _process_kp(deal_id: str, deal_title: str, deal_url: str, manager: str, client_key: str) -> dict | None:
    """КП: транскрипт или аудио из Drive → оценка."""
    folder_id = None
    try:
        folder_id = find_client_folder(client_key)
    except Exception as e:
        log.warning("deal %s: не нашли папку клиента: %s", deal_id, e)

    transcript = None

    # Сценарий A: есть Google Doc транскрипта
    if folder_id:
        try:
            transcript = find_kp_transcript(folder_id)
        except Exception as e:
            log.warning("deal %s: Drive transcript error: %s", deal_id, e)

    # Сценарий B: есть аудио → Whisper → сохраняем транскрипт обратно
    if not transcript and folder_id:
        try:
            audio_result = find_kp_audio(folder_id)
        except Exception as e:
            log.warning("deal %s: Drive audio error: %s", deal_id, e)
            audio_result = None

        if audio_result:
            audio_bytes, audio_name = audio_result
            try:
                transcript = await transcribe_bytes(audio_bytes, filename=audio_name)
                ts_filename = f"Транскрипт КП (авто) {datetime.now().strftime('%Y-%m-%d')}.txt"
                save_transcript_to_folder(folder_id, transcript, ts_filename)
                log.info("deal %s: транскрипт КП сохранён в Drive как %s", deal_id, ts_filename)
            except Exception as e:
                log.error("deal %s: Whisper ошибка (КП): %s", deal_id, e)

    # Сценарий C: ничего нет
    if not transcript:
        log.info("deal %s: нет транскрипта/аудио КП", deal_id)
        return None

    try:
        result = await score_transcript(transcript, "kp")
    except Exception as e:
        log.error("deal %s: GPT ошибка (КП): %s", deal_id, e)
        return None

    try:
        write_kp_score(deal_id, deal_title, deal_url, manager, result)
    except Exception as e:
        log.error("deal %s: Sheets ошибка (КП): %s", deal_id, e)

    log.info("deal %s: КП оценён — %s%%", deal_id, result.get("total_pct"))
    return result


def _extract_client_key(deal_title: str) -> str:
    """Извлекает ключ для поиска папки клиента в Drive из заголовка сделки Б24.

    Формат заголовка: "SM | Менеджер | https://domain.ru/" или "SM | Имя | Описание"
    """
    m = re.search(r'https?://([^/\s|]+)', deal_title)
    if m:
        return m.group(1)
    skip = {'sm', 'mp', 'seo', 'avito', 'мр', 'mr'}
    parts = [p.strip() for p in deal_title.split('|')]
    for part in reversed(parts):
        if part and part.lower() not in skip:
            return part
    return deal_title.strip().split()[0]
