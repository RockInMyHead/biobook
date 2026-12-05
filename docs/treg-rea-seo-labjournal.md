# Treg + REA-SEO для Lab-Journal (`labjournal.tech`)

Документ «изучи»: установка treg, что делает skill [rea-seo](https://treg.to/skills/rea-seo/SKILL.md), бесплатный срез D1/D2, что нужно для полного `seo-playbook.html`.

## Treg (локально)

```bash
curl -fsSL https://treg.to/install.sh | sh
echo 'export PATH="$HOME/.local/bin:$PATH"' >> ~/.zshrc && . ~/.zshrc
treg login
```

Skill REA-SEO читать с https://treg.to/skills/rea-seo/SKILL.md (в `treg skill bootstrap` имя `rea-seo` может быть «not on registry» — это нормально, workflow тот же).

**Альтернатива:** MCP `https://treg.to/mcp/` в Cursor + OAuth.

**Цель для Lab-Journal:** mode `full`, домен `labjournal.tech`, рынок **RU** (для skill/DataForSEO по умолчанию часто US `location_code` 2840 — для Яндекса нужен отдельный план или Search Console). Budget cap **$8**. Итог только **`seo-playbook.html`**.

Промпт агенту после `treg login`:

> Reverse engineer labjournal.tech SEO and AI answers. Mode full. RU primary, US optional. Cap $8. Follow rea-seo skill. Deliver seo-playbook.html.

## REA-SEO — структура (кратко)

| Часть | Содержание |
|-------|------------|
| **0 Stage** | Когда начали SEO, стадия компании (D13, снимки ranked keywords) |
| **A SEO** | Трафик → группы ключей → страницы → шаблоны страниц → изменения → ссылки |
| **B AEO** | Упоминания в ChatGPT/Gemini/Perplexity → промпты покупателя → цитируемые URL → доступ ботов |
| **C Playbook** | 6–10 ходов + генератор под бренд читателя |

Платные pull’ы: D3 keywords (~$0.02+), D5 backlinks, D6 AI answers (~$0.5–2), Jev-разметка. Бесплатно: D1 sitemap, D2 robots/HTML, D8 curl страниц.

## D1 — карта сайта (код + продукт)

Семейства URL:

- **`/guides/`** — SEO/GEO: школа, лабораторные, ELN, серия про крипто/расчёты.
- **`/sravnenie-*`**, **`/sravneniya/`** — programmatic compare (Notion, Word, ChatGPT…).
- **`/`** — продукт и конверсия.
- **Legal** — offer, privacy, requisites.

Drip: `guide_publish.py` + `wordstat_publish_schedule.json` — в индекс попадают только «живые» гайды; sitemap/`llms-full` должны совпадать с `guide_is_public()`.

## D2 — AI access (по `app.py` robots)

**Allow** на публичное: GPTBot, ChatGPT-User, ClaudeBot, anthropic-ai, PerplexityBot, Google-Extended, Applebot-Extended, cohere-ai.

**Нет явно** (чеклист REA D2): OAI-SearchBot, Claude-SearchBot, Claude-User, Perplexity-User, Bingbot для AI crawl.

**Файлы:** `llms.txt`, `llms-full.txt`, `ai.txt`, `sitemap.xml` — есть.

**Рендер:** SSR (FastAPI + шаблоны) — текст в первом HTML, хорошо для цитирования.

**Рекомендация:** добавить Allow для search/user-ботов из skill; в `llms.txt` убрать служебные SEO-метки («Вордстат») из публичного текста.

## Гипотезы до DataForSEO / D6 (проверить после login)

1. **Сильное:** compare-хаб + ELN-гайды + llms — классический AI-SEO контур.
2. **Риск:** крипто-кластер без явной связи с ELN в title/H1 размывает тематику для Google «лабораторный журнал» и для B2 («лучший журнал для студента»).
3. **AEO:** бренд «Lab-Journal» малоизвестен — ожидаем низкий recommended rate; compare-страницы и сторонние listicle (если появятся) важнее own guides.
4. **Gap:** конкуренты для B1 — eLabFTW, open-source ELN, Notion/Google Docs как substitute.

## Бесплатный отчёт (без treg)

Готовый срез **D1/D2/D8** (инвентарь URL, robots/llms, образцы HTML):

- **`biobook/docs/seo-playbook.html`** — открыть в браузере
- сырые цифры: **`biobook/docs/rea-free-data.json`**

Трафик Google, бэклинки и ответы AI помечены «не проверено»; платный прогон — через `treg login` + skill rea-seo (~$8).

## Следующий шаг (платный)

1. `treg login` (в терминале — код в браузере).
2. `treg catalog get dataforseo.google.domain.ranked_keywords` — цена, затем D3 для `labjournal.tech`.
3. D6: 20–30 промптов RU/US.
4. Пересобрать **`seo-playbook.html`** с Sankey по визитам и вкладкой AEO по промптам.

---

*Обновлено: treg CLI 1.0.0-beta.5; бесплатный playbook — 2026-12-05.*