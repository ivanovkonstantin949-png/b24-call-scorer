# B24 Call Scorer — Design Doc

## ФУНДАМЕНТ

### Проблема

Менеджеры по продажам проводят брифинги и презентации КП. Руководитель не слушает каждый звонок вручную — качество звонков не контролируется системно, нет единой метрики для сравнения МОПов.

### Пользователь

Руководитель отдела продаж / ОКК. Сценарий: Б24 создаёт/обновляет сделку → сервис автоматически оценивает звонок → рук-ль видит оценку в поле сделки и в Google Sheets. Также: ручная оценка старых сделок по ID или периоду.

### Результат (успех)

- Оценка 0-100% за брифинг и КП появляется в поле сделки Б24 и строке ЧЛ Брифинг / ЧЛ КП
- Если нет транскрипта — аудио транскрибируется через Whisper, транскрипт сохраняется в Drive
- Если нет ничего — уведомление в поле сделки "нет записи"

### Ограничения

- Стек: Python 3.11, FastAPI, httpx, Docker (задано клиентом)
- Деплой: VPS (Docker), порт задаётся через env PORT
- Бюджет: 4500₽ (WZ-21759255)
- Google SA уже создан: `ivan-call-scorer@apt-honor-485011-u7.iam.gserviceaccount.com`
- OpenRouter API (GPT-4o) уже подключён

### Аналоги

- Речевая аналитика Яндекс SpeechKit — платная, требует интеграции, без Б24-нативности
- Callibri — отдельный продукт, не встраивается в существующий Drive/Sheets workflow
- Наше решение: работает поверх уже существующей структуры папок Drive + чек-листов в Sheets клиента, без нового SaaS

---

## ENV VARS

```
B24_WEBHOOK_SECRET=        # для верификации входящих вебхуков
B24_DOMAIN=                # smirnov-marketing.bitrix24.ru
B24_OUTBOUND_HOOK=         # https://smirnov-marketing.bitrix24.ru/rest/1/TOKEN/

GOOGLE_SA_JSON=/app/sa.json
GDRIVE_MYMEET_ROOT=        # ID корневой папки mymeet в Drive

GSHEET_ID_BRIEFING=1FFENONdElM8HZ_ULs_5RphEvqa8SZ_8rVvTTz6UofHo
GSHEET_ID_KP=17ws_aVAY0wkdcih21ATjWYXKiSHDSqox3CXJrx8CNbA

OPENROUTER_API_KEY=
BASE_URL=https://openrouter.ai/api/v1
GPT_MODEL=openai/gpt-4o
WHISPER_MODEL=whisper-1   # не используется: у OpenRouter нет /audio/transcriptions

# Транскрибация — локально через faster-whisper (CPU, без API), как в Jarvis.
LOCAL_WHISPER_MODEL=small   # tiny/base/small/medium
LOCAL_WHISPER_BEAM=1
LOCAL_WHISPER_VAD=1

PORT=8000
LOG_LEVEL=INFO
```

---

## КОНТРАКТЫ

### POST /webhook/b24

**Request (form data от Б24):**

```
event=ONCRMDEALADD
data[FIELDS][ID]=28020
auth[domain]=smirnov-marketing.bitrix24.ru
```

**Response:**

```json
{ "deal_id": "28020", "result": "ok:87%", "briefing": "ok:72%", "kp": "ok:87%" }
```

### GET /score/deal/{id}

**Response:**

```json
{
  "deal_id": "28020",
  "deal_title": "ООО Ромашка",
  "briefing": {"total_pct": 72, "scores": [{"item": "...", "score": 1, "comment": "..."}]},
  "kp": {"total_pct": 87, "scores": [...]}
}
```

### POST /score/batch

**Request:**

```json
{ "deal_ids": ["28020", "27314", "27888"] }
```

**Response:**

```json
{"results": [{"deal_id": "28020", "briefing_pct": 72, "kp_pct": 87}, ...]}
```

### POST /score/period

**Request:**

```json
{ "date_from": "2026-01-01", "date_to": "2026-06-01" }
```

**Response:**

```json
{"processed": 12, "errors": 1, "results": [...]}
```

### GPT-4o scoring prompt → JSON

```json
{
  "scores": [
    { "item": "<текст критерия>", "score": 0, "comment": "<1 строка>" }
  ],
  "total_pct": 72
}
```

---

## БД / ХРАНИЛИЩЕ

SQLite не требуется. Персистентность — Google Sheets (ЧЛ Брифинг / ЧЛ КП) + поле сделки Б24.

Схема записи в Sheets:

- **ЧЛ Брифинг** (tab "ЧЛ Общий"): cols A-L метаданные, cols M+ — 32 балла (1/0)
  - A: домен/телефон, B: дата звонка, C: длительность, D: ФИО МОП, E: дата оценки, F-L: доп. поля
- **ЧЛ КП** (tab "ЧЛ КП"): cols A-F метаданные, cols G+ — 23 балла (1/0)
  - A: продукт, B: домен, C: ссылка CRM, D: дата, E: длительность, F: ФИО МОП

---

## ERROR SCENARIOS

1. **B24 вернул 401/403** → log.error, raise HTTPException(502)
2. **B24 вернул 429** → retry 3× с backoff 2s
3. **Whisper API error** → log.error, set_deal_field "Транскрибация не удалась", return "whisper_error"
4. **Нет записи звонка И нет транскрипта** → set_deal_field "Нет записи — оценить вручную", return "no_data"
5. **Sheets API недоступна** → log.error, оценка в Б24 записывается, Sheets — best effort
6. **Drive файл > 100MB** → skip download, fall back to "нет транскрипта"
7. **GPT вернул невалидный JSON** → retry 1×, если снова ошибка → RuntimeError
8. **Deal не найдена в Б24** → HTTPException(404)

---

## E2E TEST SCENARIOS

1. `POST /webhook/b24` с deal_id=28020 → ответ `{"result": "ok:NN%"}`, строка в ЧЛ КП появилась, поле сделки обновилось
2. `GET /score/deal/27314` → JSON с briefing+kp, обе строки в Sheets
3. `POST /score/batch` с ["28020","27314","27888"] → 3 результата
4. `POST /score/period` 2026-01-01..2026-06-01 → массовая обработка
5. Нет транскрипта, нет аудио → поле сделки "нет записи", Sheets не обновляется
6. Drive файл есть, но это Google Slides (не текст) → пропускается, берётся аудио
7. Whisper ошибка → graceful fallback

---

## TIME ESTIMATES

| Этап                           | Оценка       |
| ------------------------------ | ------------ |
| Design doc                     | 1ч           |
| SQL migration                  | н/а (нет БД) |
| Код (все модули)               | 4ч           |
| Интеграция SA / Drive / Sheets | 2ч           |
| Unit tests                     | 2ч           |
| Deploy (Docker, VPS)           | 1ч           |
| E2E тест с реальными сделками  | 2ч           |
| Bugfix buffer                  | 2ч           |
| **ИТОГО**                      | **14ч**      |
