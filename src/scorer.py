import json
import re
import asyncio
from pathlib import Path
import openai
from config import OPENAI_API_KEY, OPENAI_BASE_URL, GPT_MODEL

CHECKLISTS_DIR = Path(__file__).parent / "checklists"


def load_checklist(name: str) -> list[str]:
    """name: 'briefing' или 'kp'"""
    path = CHECKLISTS_DIR / f"{name}.json"
    return json.loads(path.read_text(encoding="utf-8"))


def _build_prompt(checklist: list[str], transcript: str) -> str:
    items = "\n".join(f"{i+1}. {item}" for i, item in enumerate(checklist))
    return (
        "Ты оцениваешь звонок менеджера по продажам. "
        "Проверь транскрипт по каждому пункту чек-листа и верни JSON вида:\n"
        '{"scores": [{"item": "<текст пункта>", "score": 0 or 1, "comment": "<1 строка>"}], "total_pct": <0-100>}\n\n'
        f"Чек-лист:\n{items}\n\n"
        f"Транскрипт:\n{transcript}"
    )


async def score_transcript(transcript: str, checklist_name: str) -> dict:
    """Возвращает dict с ключами scores и total_pct."""
    checklist = load_checklist(checklist_name)
    prompt = _build_prompt(checklist, transcript)

    client = openai.AsyncOpenAI(api_key=OPENAI_API_KEY, base_url=OPENAI_BASE_URL)
    # RU-сервер: OpenAI напрямую геоблокирует (403 unsupported_country). На OpenRouter
    # исключаем провайдера OpenAI, оставляя Azure и прочие; + ретраи на 429/транзиентные.
    resp = None
    last_err = None
    for attempt in range(3):
        try:
            resp = await client.chat.completions.create(
                model=GPT_MODEL,
                messages=[{"role": "user", "content": prompt}],
                response_format={"type": "json_object"},
                temperature=0,
                extra_body={"provider": {"ignore": ["OpenAI"]}},
            )
            break
        except openai.OpenAIError as e:
            last_err = e
            if attempt < 2:
                # уважаем Retry-After окна апстрима (429 у Azure ~30s)
                await asyncio.sleep((12, 30)[attempt])
                continue
            raise RuntimeError(f"GPT-4o scoring error: {e}") from e

    raw = resp.choices[0].message.content
    try:
        return json.loads(raw)
    except json.JSONDecodeError as e:
        raise RuntimeError(f"GPT вернул невалидный JSON: {raw[:200]}") from e


def format_score_html(result: dict, checklist_name: str) -> str:
    """Красивый HTML для поля Б24."""
    label = "Брифинг" if checklist_name == "briefing" else "КП"
    rows = "".join(
        f"<tr><td>{s['item']}</td>"
        f"<td style='color:{'green' if s['score'] else 'red'}'>"
        f"{'✓' if s['score'] else '✗'}</td>"
        f"<td>{s.get('comment','')}</td></tr>"
        for s in result["scores"]
    )
    return (
        f"<b>{label}: {result['total_pct']}%</b>"
        f"<table><tr><th>Пункт</th><th></th><th>Комментарий</th></tr>{rows}</table>"
    )


def format_score_text(result: dict, checklist_name: str) -> str:
    """Читаемый plain-text для string-поля Б24 (HTML там не рендерится).
    Заголовок с %, ниже список невыполненных пунктов. Детали — в Google Sheets.
    """
    label = "Брифинг" if checklist_name == "briefing" else "КП"
    failed = [s["item"] for s in result["scores"] if not s["score"]]
    lines = [f"{label}: {result['total_pct']}%"]
    if failed:
        lines.append("Не выполнено:")
        lines += [f"- {item}" for item in failed]
    return "\n".join(lines)
