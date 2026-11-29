# Аудит ИБ Lab-Journal — 29.11.2026

**Объект:** `biobook/web` (FastAPI, SQLite, prod: labjournal.tech)  
**Метод:** статический анализ кода, регрессионные тесты, критичные потоки (auth, billing, webhooks, uploads, public share).

## Резюме

Базовая модель безопасности **сильная**: сессии не доверяют `?user=`, заметки санитизируются (`nh3`), вложения с квотами и ACL, публикация эксперимента — с паролем, kernel в bwrap.

**Главный риск:** два **публичных webhook’а** без криптографической проверки (ЮKassa, Telegram) — потенциально дают бесплатный Pro и утечку PII в чужой чат.

---

## Критические (P0)

### IB-1. Webhook ЮKassa: fallback на непроверенное тело

`POST /api/billing/yookassa-webhook` — публичный. При сбое `GET /payments/{id}` используется `object` из входящего JSON → возможна подделка `payment.succeeded` и выдача Pro.

**Исправление:** применять платёж **только** после успешного GET API со `status: succeeded`; при ошибке API — 200 без выдачи Pro + алерт.

### IB-2. Telegram webhook без secret token

`POST /api/tg/webhook` принимает произвольный JSON → `/start` может добавить чужой `chat_id` в рассылку алертов (регистрации, email, оплаты).

**Исправление:** `X-Telegram-Bot-Api-Secret-Token`, публичный URL только с секретом; алерты — только `TG_CHAT_ID` из env.

---

## Высокие (P1)

| ID | Риск | Где |
|----|------|-----|
| IB-3 | `experiments/graph?scope=all` — все эксперименты любому залогиненному | `app.py` ~4070 |
| IB-4 | Legacy-пароли plaintext (`len < 64`) | `verify_password` |
| IB-5 | Нет rate limit: login, register, OCR, kernel, webhooks | nginx + app |
| IB-6 | POST `toggle_public` без CSRF-токена (есть пароль) | `experiment_detail.html` |

---

## Средние (P2)

| ID | Риск |
|----|------|
| IB-7 | Wiki edit — потенциальный XSS через `innerHTML` |
| IB-8 | MIME вложений от клиента; inline для `text/html` |
| IB-9 | Пароль ≥6 символов, нет проверки сложности |
| IB-10 | Перечисление пользователей по тексту ошибки логина |
| IB-11 | Коды приглашений ~48 бит, без TTL |
| IB-12 | `SESSION_SECRET` fallback в SQLite |
| IB-13 | Нет CSP/HSTS в приложении (нужен на прокси) |
| IB-14 | `data/db.sqlite` в дереве — риск утечки при коммите |

---

## Сильные стороны

- Cookie сессии: HttpOnly, Secure, хеш в БД, отзыв при бане/смене пароля.
- Middleware: нельзя подменить пользователя через query.
- Публичный share: `sanitize_note_html`, контроль медиа, пароль на публикацию.
- Загрузки: path traversal, квоты, тесты в `test_audit_regressions.py`.
- Админка: HMAC + отдельный cookie path, fail-closed без `ADMIN_KEY`.
- Kernel: изоляция, scrub env, таймауты.

---

## План работ (рекомендуемый порядок)

1. Починить ЮKassa webhook (только verified API).
2. Закрыть Telegram webhook (secret / отключить публичный endpoint).
3. Rate limits на auth и тяжёлые API.
4. Убрать legacy plaintext пароли.
5. Убрать или ограничить `scope=all` в графе.
6. HSTS + CSP + WAF/rate limit на `labjournal.tech`.

---

*Автоматический черновик + ручная верификация критических пунктов в `app.py`.*