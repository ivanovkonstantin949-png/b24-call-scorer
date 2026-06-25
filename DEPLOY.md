# Деплой — B24 Call Scorer

Стек: Docker + docker-compose. Образ с предзагруженной whisper-моделью (первый звонок не качает модель).

## 0. Предусловия (один раз, вне кода)

1. **Google Drive** — расшарить корневую папку mymeet на сервис-аккаунт
   `ivan-call-scorer@apt-honor-485011-u7.iam.gserviceaccount.com` как **Editor**
   (иначе авто-транскрипт не сохраняется — 403 insufficientParentPermissions).
2. **Google Sheets** — обе таблицы (ЧЛ Брифинг + ЧЛ КП) уже расшарены на тот же SA (проверено, запись идёт).
3. **Б24-вебхук** — выдать токену скоупы `crm` + `telephony` + `user`
   (без `telephony` бриф идёт только из Drive-fallback; без `user` ФИО МОП = числовой ID).

## 1. Залить проект на VPS

```bash
scp -r wz-21759255-ivan-call-scorer root@<VPS>:/opt/
ssh root@<VPS>
cd /opt/wz-21759255-ivan-call-scorer
```

## 2. Секреты

```bash
cp .env.example .env
nano .env          # заполнить B24_OUTBOUND_HOOK, OPENROUTER_API_KEY, GDRIVE_MYMEET_ROOT
# sa.json положить рядом (он в .gitignore — копировать отдельно через scp)
```

## 3. Сборка + запуск

```bash
docker compose up -d --build
docker compose logs -f          # убедиться, что стартануло
curl http://localhost:8000/health   # {"status":"ok"}
```

## 4. Публичный доступ для вебхука Б24

Б24 должен достучаться до `/webhook/b24`. Варианты:

- reverse-proxy (nginx/caddy) с HTTPS на `https://<домен>/webhook/b24` → `localhost:8000`
- либо проброс порта, если по белому IP.

## 5. Зарегистрировать исходящий вебхук в Б24

Б24 → Разработчикам → Исходящий вебхук:

- Событие: `OnCrmDealUpdate` (и/или `OnCrmDealAdd`)
- URL обработчика: `https://<домен>/webhook/b24`

## 6. Smoke-test на проде

```bash
# ручной прогон одной сделки (не дожидаясь события)
curl http://localhost:8000/score/deal/27314
```

Проверить: оценка появилась в поле сделки Б24 + новые строки в ЧЛ Брифинг/КП.

## Ручные эндпоинты (без вебхука)

- `GET  /score/deal/{id}` — одна сделка
- `POST /score/batch {deal_ids:[]}` — список
- `POST /score/period {date_from,date_to}` — все сделки за период (YYYY-MM-DD)

## Тюнинг скорости транскрипции (env)

| Переменная            | Дефолт  | Эффект                                   |
| --------------------- | ------- | ---------------------------------------- |
| `LOCAL_WHISPER_MODEL` | `small` | `base` ~1.6x быстрее, но врёт на именах  |
| `LOCAL_WHISPER_BEAM`  | `1`     | выше = точнее/медленнее                  |
| `LOCAL_WHISPER_VAD`   | `1`     | отсекает тишину, ускоряет длинные звонки |

`small`+beam1+VAD ≈ 0.4–0.7x realtime на CPU (10-мин звонок ≈ 4–7 мин).
