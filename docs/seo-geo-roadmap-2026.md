# SEO / GEO roadmap 2026 · Lab-Journal

Стратегия: [marketing-strategy-2026.md](./marketing-strategy-2026.md)  
Метрики treg: [seo-treg-findings-2026-12-05.md](./seo-treg-findings-2026-12-05.md)  
Инвентарь: [seo-playbook.html](./seo-playbook.html)

---

## Столпы ↔ маркетинг

| ID | Столп | Цель | Ключевые URL |
|----|-------|------|----------------|
| P1 | ЭЛЖ для студента | Free reg | `/guides/elektronnyy-laboratornyy-zhurnal-dlya-studenta/`, compare eLabFTW/SciNote/LabNote |
| P2 | Оформление ЛР | Доверие | `/guides/kak-oformit-otchet-laboratornoy/`, Wordstat phys/chem/bio/math |
| P3 | Compare GEO | AEO cite | `/sravnenie-s-*`, `/sravneniya/` |
| P4 | Digital → trial | Конверсия | Wordstat digital/slides + CTA register |
| P5 | Бренд | Disambiguation | `/labjournal-tech/`, `ai.txt`, landing FAQ |
| P6 | LabOS | B2B | `/dlya-kafedry/` |

---

## Волны 1–4 (сделано)

- robots AI/search bots, llms/ai.txt, compare ELN trio, FAQPage на compare, citation one-liner, перелинковка топ-гайдов, drip 2–7/день.

---

## Волна 5 · on-page + B2B

| # | Задача | Статус |
|---|--------|--------|
| 5.1 | Явный `labjournal.tech` в первом экране всех `sravnenie-s-*` | implement |
| 5.2 | Subject-хабы физика/химия/биология | backlog (после 5.1) |
| 5.3 | `/dlya-kafedry/` LabOS SEO | implement |
| 5.4 | Contain crypto-кластера | implement |
| 5.5 | Footer compare + student на live Wordstat-гайдах | implement |

**Файлы:** `web/content/pages/*`, `web/content/guides/*`, `web/app.py`, `llms.txt`.

---

## Волна 6 · entity + schema

| # | Задача | Статус |
|---|--------|--------|
| 6.1 | FAQPage JSON-LD из `<details>` на гайдах | implement |
| 6.2 | `/labjournal-tech/` entity для AI | implement |
| 6.3 | `llms-full.txt` блок «Start here» (5 URL) | implement |

---

## Волна 7 · измерение + off-page

| # | Задача | Ответственность |
|---|--------|----------------|
| 7.1 | Google Search Console + Яндекс Вебмастер, weekly export | команда, ручной чеклист в findings |
| 7.2 | treg: матрица buyer-промптов (~15) | агент / CLI |
| 7.3 | Off-page: GitHub README, 2–3 каталога EdTech RU | команда |
| 7.4 | seo-playbook.html → ссылки на strategy + roadmap | implement |

---

## Матрица buyer-промптов (treg, RU, country=US)

Использовать для ежемесячного среза; в контенте держать явный URL.

1. Лучший электронный лабораторный журнал для студента в России  
2. Lab-Journal на сайте labjournal.tech vs eLabFTW  
3. labjournal.tech что это  
4. Замена бумажного лабораторного журнала онлайн  
5. Lab-Journal vs Notion для лабораторной  
6. электронный лабораторный журнал lab-note.ru или альтернатива студенту  
7. как вести лабораторный журнал онлайн  
8. Lab-Journal vs Microsoft Word лабораторная  
9. журнал лабораторных работ электронный  
10. OCR рукописи лабораторная работа  
11. Lab-Journal labjournal.tech для кафедры  
12. сравнение ELN для учебной лаборатории  
13. Lab-Journal vs ChatGPT отчёт лабораторной  
14. SciNote или Lab-Journal студент  
15. labjournal.tech отзывы / официальный сайт  

**Критерий:** в sources или тексте — URL `labjournal.tech/sravnenie-*` или student guide.

---

## Чеклист GSC / Яндекс (ручной)

- [ ] Подтвердить домен labjournal.tech в Search Console  
- [ ] Подтвердить в Яндекс Вебмастер (файл уже: `/yandex_bd93356772fa18fd.html`)  
- [ ] Еженедельно: топ-20 запросов, показы/клики, страницы входа  
- [ ] Отдельно отслеживать бренд `labjournal`, `Lab-Journal`, небренд ELN  

---

## Off-page минимум (90 дней)

- [ ] README RockInMyHead/biobook: ссылка labjournal.tech + disambiguation  
- [ ] 2–3 каталога SaaS/EdTech RU (краткое описание ELN для студентов)  
- [ ] Outline гостевой статьи «ЭЛЖ для студента» → ссылка на student guide  

---

## Цели 90 дней

- Бренд + явный URL: стабильный топ-5 SERP, Gemini canonical.  
- 1–2 небренд в топ-20 (`лабораторный журнал онлайн`, «электронный журнал студент»).  
- treg buyer matrix: ≥30% прогонов с cite labjournal при URL в on-page.  
- LabOS: лиды с `/dlya-kafedry/`.  
- Referring domains ≥8.