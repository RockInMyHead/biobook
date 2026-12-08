# Развертывание Lab-Journal

> Актуальные реквизиты доступа, инфраструктура и ключи — в корневом [`../deploy.md`](../deploy.md).

## CI/CD (GitHub Actions)

Репозиторий: [RockInMyHead/biobook](https://github.com/RockInMyHead/biobook)

| Workflow | Когда | Что делает |
|----------|--------|------------|
| `.github/workflows/ci.yml` | PR + push в `main` (web/) | `compileall` + smoke-import FastAPI |
| `.github/workflows/deploy.yml` | push в `main` + manual | rsync `web/` → `/opt/bio-notebook/web` (без `data/`), restart `biobook`, smoke HTTP, IndexNow |

Secrets (Settings → Secrets → Actions): `DEPLOY_SSH_KEY`, `DEPLOY_HOST`, `DEPLOY_USER`, `DEPLOY_PORT`.  
Первичная установка ключа: `./scripts/ci-setup-deploy-key.sh` (нужен SSH `user1` на прод).

Прод: `user1@176.109.103.209`, сервис `biobook`, канон https://labjournal.tech.  
`/etc/biobook.env` и `web/data/` **не** перезаписываются деплоем.

## Быстрый деплой

```bash
# Актуальный сервер: ubuntu@95.163.215.131 (VK Cloud), ключ ./anticus-front.pem
# Не заливать venv и data — на сервере своё окружение и пользовательские данные.
tar -czf /tmp/bio-notebook-deploy.tar.gz \
  -C biobook --exclude=venv --exclude='*/venv' --exclude=.git --exclude=data --exclude='*/data' .
scp -i ./anticus-front.pem /tmp/bio-notebook-deploy.tar.gz ubuntu@95.163.215.131:/tmp/
ssh -i ./anticus-front.pem ubuntu@95.163.215.131 \
  "sudo tar -xzf /tmp/bio-notebook-deploy.tar.gz -C /opt/bio-notebook && \
   sudo rm /tmp/bio-notebook-deploy.tar.gz && sudo systemctl restart biobook"
rm /tmp/bio-notebook-deploy.tar.gz
```

## На сервере

- **URL:** https://anticus.tech/bio-notebook/
- **Путь:** `/opt/bio-notebook/web`
- **Сервис:** `biobook.service` (uvicorn, порт `127.0.0.1:3001`)
- **Админка лаб. журнала (отдельно от сайта):** https://anticus.tech/bio-notebook/lab-admin — задайте ADMIN_KEY в окружении
- Старый URL `/bio-notebook/admin` перенаправляет на `/lab-admin`

## Канонический домен (актуально)

- **Прод:** https://labjournal.tech  
- **ВМ:** `user1@176.109.103.209`, код `/opt/bio-notebook/web`, сервис `biobook`  
- **Nginx:** `deploy/nginx-labjournal.tech.conf`  
- Старый **bionotebook.ru** → 301 на labjournal.tech (после DNS+SSL)

Env (`/etc/biobook.env`):

```bash
BASE_PATH=
SITE_ORIGIN=https://labjournal.tech
LEGAL_BASE_URL=https://labjournal.tech
COOKIE_SECURE=true
LEGACY_HOSTS=bionotebook.ru,www.bionotebook.ru,www.labjournal.tech
```

## Яндекс ID (OAuth)

1. Создайте / обновите приложение: https://oauth.yandex.ru/client/new  
   - **Redirect URI:** `https://labjournal.tech/auth/yandex/callback`
   - (legacy) `https://bionotebook.ru/auth/yandex/callback` — пока живёт 301
   - Права: login:email, login:info

2. В `/etc/biobook.env` — `YANDEX_CLIENT_ID` / `YANDEX_CLIENT_SECRET`, `SITE_ORIGIN=https://labjournal.tech`.

3. Перезапуск: `systemctl restart biobook`

Кнопка «Быстрая регистрация через Яндекс» появляется только когда заданы оба ключа.

## SMTP (подтверждение email при регистрации)

В `/etc/biobook.env` (права `600`, не коммитить) — Яндекс Почта, приложение:

```bash
SMTP_HOST=smtp.yandex.ru
SMTP_PORT=465
SMTP_SSL=true
SMTP_USER=rmyhead@yandex.ru
SMTP_PASSWORD=<пароль_приложения>
SMTP_FROM=rmyhead@yandex.ru
EMAIL_VERIFY_TTL_HOURS=48
```

После регистрации по паролю письмо со ссылкой `/verify-email?token=…`; вход без подтверждения блокируется. Яндекс ID считается подтверждённым. Существующие аккаунты grandfathered (`email_verified` по умолчанию `true`).

## OCR через OpenRouter

В `/etc/biobook.env` (права `600`, не коммитить):

```bash
OCR_API_KEY=sk-or-v1-...
OCR_API_URL=https://openrouter.ai/api/v1/chat/completions
OCR_VISION_MODEL=qwen/qwen-2.5-vl-7b-instruct
HTTP_PROXY=http://USER:PASS@HOST:PORT
HTTPS_PROXY=http://USER:PASS@HOST:PORT
NO_PROXY=api.yookassa.ru,127.0.0.1,localhost,::1
AI_HTTP_PROXY=http://USER:PASS@HOST:PORT
TG_HTTP_PROXY=http://USER:PASS@HOST:PORT
```

Исходящий трафик (OCR, ИИ, Telegram, OAuth Яндекс, Whisper) идёт через прокси (`HTTP_PROXY` / `AI_HTTP_PROXY`). **ЮKassa** в коде всегда **без прокси** (`trust_env=False`). `NO_PROXY` — для curl/утилит и как подстраховка; на `biobook` для `api.yookassa.ru` главное — отдельный httpx-клиент. После изменений: `sudo systemctl restart biobook`.

## Ежедневный отчёт в Telegram (21:00)

При заданных `TG_BOT_TOKEN` и чатах (`TG_CHAT_ID` или подписка через `/start`) сервис **каждый день в 21:00** (часовой пояс `ADMIN_TZ_OFFSET_HOURS`, по умолчанию UTC+3) отправляет сводку за календарный день:

- уникальные посетители (фильтр «люди», как в админ-аналитике);
- среднее время на сайте (от первого до последнего просмотра за день);
- число регистраций.

Опции в `/etc/biobook.env`:

```bash
DAILY_REPORT_ENABLED=1
DAILY_REPORT_HOUR=21
DAILY_REPORT_MINUTE=0
```

Состояние «уже отправлено сегодня» — в `web/data/daily_site_report_state.json` на сервере.

## Журнал Telegram-бота

В режиме опроса команда `/logs` показывает 10 последних записей. `/logs errors` оставляет ошибки и предупреждения. Число записей можно задать командой `/logs 20` или `/logs errors 20`. Журнал доступен чатам, перечисленным через запятую в `TG_CHAT_ID` в `/etc/biobook.env`.

В SQLite хранятся до 500 последних записей. Чтобы проверить сбой, когда бот не отвечает, откройте журнал службы:

```bash
sudo journalctl -u biobook -f | grep --line-buffered 'telegram event='
```

Записи содержат этап сбоя, HTTP-код, код Telegram, класс исключения и длительность запроса, когда эти данные доступны. При сбое опроса журнал показывает задержку до следующей попытки и отмечает восстановление связи.

## Обновление после аудита

- Задайте уникальные `ADMIN_KEY`, `SESSION_SECRET` и, при необходимости, `OAUTH_STATE_SECRET` в закрытом окружении. Панель администратора без `ADMIN_KEY` отключена. После обновления пользователи войдут снова, так как приложение хранит новые сессии в SQLite.
- Перед обновлением сохраните SQLite, каталог вложений и папку блокнотов. При первом запуске приложение связывает прежние загрузки с экспериментами или чатами, где их удалось однозначно определить. Неопределённые загрузки остаются на диске. Для выдачи браузеру требуется подтверждённая связь с аккаунтом или опубликованной записью.
- Для Python-ячеек нужен Linux с bubblewrap и разрешёнными пользовательскими пространствами имён. Если профиль контейнера запрещает создание этих пространств имён, как стандартный профиль Docker Desktop, приложение отключает запуск ячеек. Проверьте запуск на целевом Linux-хосте.
- В Docker Tailwind собирается из lock-файла. При установке через systemd выполните `npm ci` и `npm run build:css` в `web/`. Для PDF установите DejaVu Sans либо задайте путь к подходящему TrueType-шрифту в `PDF_EXPORT_FONT`.

## Обмен с Jira

В закрытом окружении службы задайте `LABJOURNAL_JIRA_URL` (HTTPS-адрес Jira) и `LABJOURNAL_JIRA_PROJECTS` (JSON со связями, например `{"a1b2c3d4":"LAB"}`). Службе нужен сетевой доступ к Jira, а учётке — права на чтение задач и записей времени в подключённом проекте.

- Data Center. Укажите адрес с путём установки, если он есть. В `LABJOURNAL_JIRA_TOKEN` укажите PAT сервисной учётки.
- Cloud. Укажите адрес сайта `https://<site>.atlassian.net` и ID сайта в `LABJOURNAL_JIRA_CLOUD_ID`. В `LABJOURNAL_JIRA_TOKEN` укажите токен Atlassian с правами чтения. Для токена личной учётки укажите её email в `LABJOURNAL_JIRA_EMAIL`. Для токена сервисной учётки используется Bearer без email. API вызывается через `api.atlassian.com`. [Настройка токенов Atlassian](https://support.atlassian.com/atlassian-account/docs/manage-api-tokens-for-your-atlassian-account) · [Токены сервисных учёток](https://support.atlassian.com/user-management/docs/manage-api-tokens-for-service-accounts/)

Владелец запускает импорт на вкладке «Календарь и часы». Импорт читает задачи и записи времени через REST API Jira. При повторе обновляются связанные задачи и импортированные записи за выбранный период. Сначала выполните обмен в тестовом проекте и сравните записи и длительность с Tempo. Если Jira Cloud исключает старые записи из поиска по датам, сверяйте историю с журналом времени соответствующих задач.

С префиксом установки и действующей сессией Lab-Journal владелец может получить задачи и время через `GET /api/projects/{project_id}/exchange?start=ГГГГ-ММ-ДД&end=ГГГГ-ММ-ДД`. Участники проекта могут записать время через `POST /api/projects/{project_id}/worklogs` с JSON `{"task_id":"…","date":"2027-03-10","minutes":45,"description":"Калибровка"}`. Для создания задач используется `POST /api/projects/{project_id}/tasks`.

## Миграция паролей

1. На время обновления остановите старую версию приложения. До обновления сделайте защищённую резервную копию SQLite с ограниченным доступом и сроком хранения по правилам оператора. Старые копии, дампы и снимки могут содержать открытые пароли.
2. После установки зависимостей запустите новую версию. До приёма запросов приложение одной транзакцией заменит открытые пароли на Argon2id с параметрами `m=19456 KiB, t=2, p=1`, отдельной случайной солью в 16 байт и включённым `secure_delete`. Для старых PBKDF2-записей входом для Argon2id служит прежний дайджест. После миграции в базе остаются результат Argon2id и соль предыдущего алгоритма, нужная для проверки. При успешном входе приложение хеширует пароль напрямую с Argon2id. Повторный запуск сохраняет уже мигрированные записи. При ошибке транзакция откатывается, приложение прерывает запуск. Откат на старую версию требует отдельного плана, поскольку прежний код не понимает Argon2id. [OWASP Password Storage Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html#upgrading-legacy-hashes).
3. Сверьте счётчики миграции в журнале и проверьте вход тестовыми учётными записями. `SELECT COUNT(*) FROM users WHERE password_was_plaintext = 1;` вернёт число мигрированных учётных записей, которые ещё используют прежний пароль. При смене или сбросе пароля отметка снимается. Если исторически встречались открытые пароли, внешне совпадающие с записью хеша, для таких записей потребуется сброс.
4. Проверьте копии БД, журналы, диагностические выгрузки и снимки перед их дальнейшим использованием. Для SQLite в режиме WAL проведите контрольную точку с усечением WAL в окне обслуживания: `PRAGMA wal_checkpoint(TRUNCATE);`. Проверяйте успешность операции и учитывайте отдельные копии и снимки хранилища.

При развёртывании через GitHub Actions зависимость устанавливается в окружение службы. Перед изменением модуля хеширования workflow сохраняет снимок SQLite в `/var/backups/biobook` с доступом только для root и проверяет его целостность.

Для новых паролей используются длина от 8 до 256 символов, проверка на контекстные слова (BioLab, BioBook, BioNotebook, LabJournal, LabOS, Admin и соответствующие русские варианты из кода) и локальная проверка 3 336 подходящих паролей из опубликованного набора Марка Бёрнетта. Файл `web/breached_passwords.sha256` содержит SHA-256-дайджесты для проверки принадлежности к списку. Источник — [зафиксированная версия списка SecLists](https://github.com/danielmiessler/SecLists/blob/2e3e92569043d24297ca6c35070078e5cf41651e/Passwords/Common-Credentials/xato-net-10-million-passwords-10000.txt).

Вход ограничен 100 попытками за 5 минут с одного IP и 12 попытками для пары IP и введённого логина за то же время. Проверьте, что прокси передаёт Uvicorn фактический адрес клиента, а Uvicorn принимает заголовки только от доверенного прокси. Для регистрации установлен лимит 20 попыток в час с одного IP, для восстановления — 12 запросов за 15 минут с IP и 3 запроса на адрес. Не включайте запись тел запросов к этим формам в прокси, APM и диагностике.

### Восстановление по почте

Для включения укажите в закрытом окружении `PASSWORD_SMTP_HOST` и `PASSWORD_SMTP_FROM`. SMTP использует TLS с проверкой сертификата и портом `465` по умолчанию. Порт переопределяется через `PASSWORD_SMTP_PORT`. Если релей требует вход, добавьте `PASSWORD_SMTP_USERNAME` и `PASSWORD_SMTP_PASSWORD`. Убедитесь, что `SITE_ORIGIN` и `BASE_PATH` указывают на канонический HTTPS-адрес. Проверьте доставку на тестовый ящик.

Пользователь подтверждает адрес в настройках аккаунта после ввода текущего пароля. Код сброса действует 10 минут и используется один раз. После сброса прежние сессии и оставшиеся коды отзываются. Пользователям с неподтверждённой почтой нужен предусмотренный оператором способ восстановления с проверкой личности. Для входа только через Яндекс ID восстановление доступа выполняется у провайдера.

### Решение о принудительном сбросе

Если подтверждён доступ посторонних к открытым паролям или надёжно исключить его невозможно, принудительно сбросьте пароли затронутых пользователей и отзовите их сессии. До массового сброса подготовьте безопасный канал восстановления для пользователей с неподтверждённой почтой. Если проверка установила, что доступ был строго ограничен и признаков компрометации нет, задокументируйте основания для отказа от массового сброса. Для неактивных учётных записей с переходным форматом установите срок вывода из эксплуатации или сброса.

Меры защиты и порядок работы с копиями относятся к обязанностям оператора по статье 19 152-ФЗ. Если установлен инцидент, подпадающий под часть 3.1 статьи 21, оператор уведомляет Роскомнадзор о нём в течение 24 часов и сообщает результаты внутреннего расследования в течение 72 часов. [Текст 152-ФЗ](https://mintrud.gov.ru/docs/laws/130).

Для подтверждения полного OWASP ASVS 5.0 Level 2 нужна проверка всех применимых требований, включая обязательную многофакторную аутентификацию или сочетание факторов по 6.3.3. [OWASP ASVS 5.0, раздел V6](https://github.com/OWASP/ASVS/blob/v5.0.0/5.0/en/0x15-V6-Authentication.md).
