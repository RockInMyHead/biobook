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

## Дальше (treg)
- Повторить AI-промпты через 2–4 недели после индексации compare URL.
- Яндекс / Search Console (бренд и RU не-бренд).
- Исторические ranked keywords при появлении трафика в Google.