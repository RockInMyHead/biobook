# SEO по данным treg (2026-12-05)

Баланс после сбора: ~$0.97 из $1.00.

## DataForSEO
- `labjournal.tech` + US/en, limit 150: **0 ключей** в Google (сайт молодой / трафик в Яндексе).
- RU location: невалидные пары в API (40501) — повторить с актуальным `location_code` из Labs locations.

## Google SERP (Cloro, gl=RU, hl=ru, ~$0.002/запрос)

| Запрос | labjournal.tech в топ-15 | Кто в топ-5 |
|--------|--------------------------|-------------|
| электронный лабораторный журнал | нет | lab-note.ru, dchem.ru, … |
| лабораторный журнал онлайн | нет | lab-note.ru, … |
| как оформить лабораторную работу | нет | studwork, zaochnik, … |
| Lab-Journal | **#5** | Tarkov wiki, LabArchives, … |
| журнал лабораторных работ | нет | магазины бланков, вузы |
| эл. журнал для студентов | нет | lab-note.ru, … |

## Внедрённые правки (код)
- Title/description главной и `/guides/` под RU-запросы.
- FAQ + JSON-LD: вопросы про ЭЛЖ для студента и оформление лабораторной.
- Блок «Часто ищут» + ItemList schema на главной.
- Перелинковка на compare-хаб и топ-гайды.

## ChatGPT (Cloro, country=US, RU-промпты, 2026-12-05)

| Промпт | Упоминает labjournal.tech |
|--------|---------------------------|
| Лучший ЭЛЖ для студента в России | **нет** (elabFTW, SciNote…) |
| Что за labjournal.tech | да, но путает с eLabJournal |
| Замена бумажного журнала | нет (Notion, OneNote…) |
| Lab-Journal vs Notion | **да**, цитирует labjournal.tech |

Правки: disambiguation в `ai.txt`, FAQ, герой главной, таблица в гайде для студента.

## Backlinks (treg summary)

~3 referring domains, ~103 pages to domain (молодой профиль). Рост — гайды, GitHub, каталоги.

## После волны 3 (compare eLabFTW / SciNote / LabNote, deploy `b364d16`, ~$0.06 treg)

### Код
- Страницы: `/sravnenie-s-elabftw/`, `/sravnenie-s-scinote/`, `/sravnenie-s-labnote/`
- Перелинковка: хаб `/sravneniya/`, `llms.txt`, `ai.txt`, гайд для студента, главная «Часто ищут», хаб ELN.

### Google SERP (Cloro, gl=RU, hl=ru)

| Запрос | labjournal.tech в топ-15 | Заметка |
|--------|--------------------------|---------|
| Lab-Journal vs eLabFTW | нет | топ — elabftw.net, PMC, GitHub |
| Lab-Journal SciNote студент | нет | SciNote blog, маркетплейсы «lab notebook» |
| электронный лабораторный журнал lab-note | **#6** | hub `/sravnenie-elektronnyh-laboratornyh-zhurnalov/`; #1 lab-note.ru |

Новые URL `/sravnenie-s-labnote/` в SERP по этим трём запросам **не появились** (ожидаемо сразу после деплоя).

### ChatGPT (Cloro, country=US)

| Промпт | Новые compare URL в sources |
|--------|----------------------------|
| Лучший ЭЛЖ для студента в России | **нет** (eLabFTW, Notion, LabNote lab-note.ru…) |
| Lab-Journal vs eLabFTW для лабораторной | **нет** (просит ссылку на конкретный Lab-Journal; sources — elabftw.net, GitHub) |

Баланс treg после прогона: **~$0.94**.

Сырые ответы: `biobook/rea/w3-serp-*.json`, `biobook/rea/w3-chatgpt-*.json` (локально, без коммита).

## Волна 4 (2026-12-05, treg ~$0.30, код AEO)

### Код
- FAQ на лендинге: «Где официальный сайт Lab-Journal?»; compare-ссылки в FAQ про eLabFTW/SciNote/LabNote.
- `ai.txt` / `llms.txt`: citation one-liner; disambiguation от github LabJournal / eLabJournal.
- Compare-страницы: **FAQPage** JSON-LD из `<details>`; `genre: comparison` для всех `sravnenie-s-*`.
- Перелинковка 5 топ-гайдов → compare; блок на `/guides/`.
- JSON-LD главной: `labjournal.tech` в alternateName, ItemList + eLabFTW и хаб.

### Google SERP (Cloro, gl=RU)

| Запрос | labjournal в топ-15 |
|--------|---------------------|
| электронный лабораторный журнал | нет |
| лабораторный журнал онлайн | **#8** — hub ELN |
| журнал лабораторных работ | нет (бумажные бланки) |
| labjournal.tech | нет в органике (смешение с eLabJournal) |
| электронный … студент | нет |

### Google AI Mode (2 ВЧ)
- labjournal в sources: **нет** (оба запроса).

### ChatGPT (US, RU-промпты)

| Промпт | labjournal.tech |
|--------|-----------------|
| Лучший ЭЛЖ студент РФ | нет |
| Замена бумажного журнала | нет |
| Что такое labjournal.tech | путает с github LabJournal / slidetodoc eLabJournal |
| **Lab-Journal на labjournal.tech vs eLabFTW** | **да** (`labjournal.tech/` в sources) |
| vs Notion | нет (регрессия в этом прогоне) |

### Gemini (US)
- `labjournal.tech`: **да**, canonical `https://labjournal.tech/`.
- лучший ЭЛЖ студент Россия: нет labjournal.

Сырьё: `biobook/rea/w4-*.json`. Баланс treg после волны 4: **~$0.91**.

## Волна 5–6 (стратегия + SEO, 2026-12-05)

### Документы
- [marketing-strategy-2026.md](./marketing-strategy-2026.md) — 70% B2C / 30% LabOS.
- [seo-geo-roadmap-2026.md](./seo-geo-roadmap-2026.md) — волны 5–7, матрица buyer-промптов.

### Код
- Все `sravnenie-s-*`: блок `lj-canon` с **labjournal.tech**.
- Страницы `/labjournal-tech/`, `/dlya-kafedry/` (LabOS форма → `/api/labos-lead`).
- FAQPage JSON-LD на гайдах с `<details>`; `llms-full` секция Start here.
- Перелинковка guides → student + compare; крипто-гайды — `lj-eln-bridge`.

### treg волна 7 (пилот 5 промптов, pre/post deploy контента)

| Промпт | labjournal в ответе |
|--------|---------------------|
| Лучший ЭЛЖ студент РФ | нет |
| Lab-Journal на labjournal.tech vs eLabFTW | **да** |
| labjournal.tech официальный сайт | **да** |
| Lab-Journal labjournal.tech для кафедры | **да** |
| Lab-Journal vs Word | нет |

Сырьё: `rea/w7-*.json`. Полная матрица — [seo-geo-roadmap](./seo-geo-roadmap-2026.md).

### GSC / Яндекс / off-page

Чеклист в seo-geo-roadmap §7.1–7.3 (ручная работа команды).

## Дальше (treg)
- Ежемесячно: buyer-матрица + 6 SERP RU.
- Яндекс / Search Console (бренд и RU не-бренд).
- Исторические ranked keywords при появлении трафика в Google.