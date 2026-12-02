#!/usr/bin/env python3
"""Generate Wordstat-oriented student/school guide articles for Lab-Journal."""
from __future__ import annotations

import json
import re
import shutil
import sys
import textwrap
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CLUSTER_ASSETS = Path.home() / ".cursor/projects/Users-artembutko-Desktop-antukus/assets"
GUIDE_DIR = ROOT / "web" / "content" / "guides"
STATIC_DIR = ROOT / "web" / "static"
MANIFEST = GUIDE_DIR / "wordstat_guides_manifest.json"

EXISTING_SLUGS = {
    "kak-oformit-otchet-laboratornoy",
    "kak-vesti-laboratornyy-zhurnal",
    "vyvod-laboratornoy-raboty",
    "oformlenie-laboratornoy-raboty-trebovaniya-primer",
    "zhurnal-laboratornyh-rabot-chto-pisat-oformit",
    "oformlenie-laboratornogo-zhurnala-gost-kafedra",
    "foto-v-laboratornom-zhurnale-snimki-ocr",
    "elektronnyy-laboratornyy-zhurnal-dlya-studenta",
    "protokol-laboratornogo-opyta-kak-zapolnit",
    "raschety-pogreshnost-laboratornaya-zhurnal",
    "golosovoy-vvod-laboratornyy-zhurnal-diktovka",
    "eksport-otcheta-docx-pdf-iz-zhurnala",
    "ii-agent-po-zapisyam-laboratorii",
    "istoriya-versiy-zapisey-laboratornyy-zhurnal",
    "podgotovka-k-zashite-laboratornoy-iz-zhurnala",
}

CLUSTER_HERO = {
    "lab": "guide-ws-cluster-lab.jpg",
    "phys": "guide-ws-cluster-physics.jpg",
    "chem": "guide-ws-cluster-chemistry.jpg",
    "bio": "guide-ws-cluster-biology.jpg",
    "math": "guide-ws-cluster-math.jpg",
    "gost": "guide-ws-cluster-gost.jpg",
    "vkr": "guide-ws-cluster-thesis.jpg",
    "school": "guide-ws-cluster-school.jpg",
    "slides": "guide-ws-cluster-slides.jpg",
    "digital": "guide-ws-cluster-digital.jpg",
}


def slugify(text: str) -> str:
    translit = {
        "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "e",
        "ж": "zh", "з": "z", "и": "i", "й": "y", "к": "k", "л": "l", "м": "m",
        "н": "n", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u",
        "ф": "f", "х": "h", "ц": "ts", "ч": "ch", "ш": "sh", "щ": "sch", "ъ": "",
        "ы": "y", "ь": "", "э": "e", "ю": "yu", "я": "ya",
    }
    out = []
    for ch in text.lower():
        if ch in translit:
            out.append(translit[ch])
        elif ch.isalnum():
            out.append(ch)
        elif ch in " -_":
            out.append("-")
    slug = re.sub(r"-+", "-", "".join(out)).strip("-")
    return slug[:72]


def body_html(topic: dict) -> str:
    t = topic["title_plain"]
    focus = topic["focus"]
    cluster = topic["cluster"]
    product = (
        '<p class="cta-inline"><a href="/login?mode=register"><strong>Создать журнал</strong></a> · '
        '<a href="/guides/">Все статьи</a> · <a href="/#ceny">Тарифы</a></p>'
    )
    digital = ""
    if cluster in {"lab", "phys", "chem", "bio", "math", "digital", "school"}:
        digital = (
            "<p>Электронный журнал Lab-Journal помогает вести записи по этапам, прикреплять фото прибора "
            "и собрать отчёт в Word или PDF — бесплатный старт без карты. Методичка кафедры или школы важнее любого шаблона.</p>"
        )
    return textwrap.dedent(
        f"""\
        <p><strong>Кратко.</strong> {focus} Ниже — практический чек-лист для школьников и студентов: что включить в работу, типичные ошибки и как сдать без лишней переделки.</p>

        <h2 id="chto-nuzhno">Что обычно требуют</h2>
        <ul>
        <li>чёткая формулировка темы и цели;</li>
        <li>ход работы или логика рассуждения по шагам;</li>
        <li>таблицы, расчёты, графики — если это предмет {t};</li>
        <li>вывод своими словами, без копипаста из интернета;</li>
        <li>оформление по методичке (шрифт, поля, титул).</li>
        </ul>

        <h2 id="struktura">Структура работы</h2>
        <p>Универсальный каркас (уточняйте у преподавателя): введение → основная часть → заключение → список источников (если нужен). Для лабораторных добавляют теорию, оборудование, ход опыта, обработку результатов.</p>

        <h2 id="oshibki">Частые ошибки</h2>
        <ul>
        <li>нет единиц измерения в таблице;</li>
        <li>вывод не связан с полученными числами;</li>
        <li>фото прибора без подписи «что на снимке»;</li>
        <li>переписанный отчёт у одногруппника — риск на проверке оригинальности.</li>
        </ul>

        <h2 id="checklist">Чек-лист перед сдачей</h2>
        <ol>
        <li>Сверьте титул и нумерацию с методичкой.</li>
        <li>Проверьте формулы, знаки после запятой и подписи осей на графике.</li>
        <li>Прочитайте вывод вслух — он должен отвечать на цель работы.</li>
        <li>Сохраните копию в PDF и на флешке/облаке.</li>
        </ol>

        <h2 id="faq">Вопросы</h2>
        <details>
        <summary>Можно ли сдать отчёт, набранный в телефоне?</summary>
        <p>Если кафедра разрешает электронный формат — да. Иначе печать + подпись. Уточните у преподавателя до дедлайна.</p>
        </details>
        <details>
        <summary>Где взять образец {t}?</summary>
        <p>У преподавателя, в методичке кафедры или в разделе <a href="/guides/">статей Lab-Journal</a>. Не копируйте чужие цифры.</p>
        </details>

        {digital}
        {product}
        """
    )


def build_topics() -> list[dict]:
    topics: list[dict] = []
    seen: set[str] = set()

    def add(slug: str, h1: str, seo: str, desc: str, focus: str, cluster: str, title_plain: str):
        if slug in seen or slug in EXISTING_SLUGS:
            return
        seen.add(slug)
        hero = f"guide-ws-{slug}-hero.jpg"
        topics.append(
            {
                "slug": slug,
                "h1": h1,
                "seo_title": seo,
                "title": h1,
                "description": desc,
                "focus": focus,
                "cluster": cluster,
                "title_plain": title_plain,
                "hero_image": hero,
                "cluster_hero": CLUSTER_HERO[cluster],
                "published": "2026-12-03",
                "updated": "2026-12-03",
                "author": "Команда Lab-Journal",
                "body_html": "",
            }
        )

    school_subjects = [
        ("физика", "phys"),
        ("химия", "chem"),
        ("биология", "bio"),
        ("математика", "math"),
        ("информатика", "digital"),
        ("география", "school"),
        ("экология", "bio"),
    ]
    for grade, label in [("9-klass", "9 класс"), ("10-klass", "10 класс"), ("11-klass", "11 класс")]:
        for subj_ru, cluster in school_subjects:
            slug = f"laboratornaya-rabota-{slugify(subj_ru)}-{grade}"
            h1 = f"Лабораторная работа по {subj_ru} {label}"
            add(
                slug,
                h1,
                f"{h1}: как оформить отчёт и сдать",
                f"Оформление лабораторной по {subj_ru} для {label}: цель, ход, таблица, вывод. Чек-лист для школьника.",
                f"Школьная лабораторная по {subj_ru} ({label}) часто ищут перед контрольной или зачётом.",
                cluster,
                h1,
            )

    uni_labs = [
        ("физике", "механика", "phys"),
        ("физике", "оптика", "phys"),
        ("физике", "электричество", "phys"),
        ("химии", "органическая", "chem"),
        ("химии", "неорганическая", "chem"),
        ("химии", "аналитическая", "chem"),
        ("биологии", "ботаника", "bio"),
        ("биологии", "зоология", "bio"),
        ("биологии", "микробиология", "bio"),
        ("математике", "анализ", "math"),
        ("математике", "статистика", "math"),
    ]
    for subj, branch, cluster in uni_labs:
        slug = f"laboratornaya-{slugify(subj)}-{slugify(branch)}-student"
        h1 = f"Лабораторная по {subj}: {branch}"
        add(
            slug,
            h1,
            f"{h1} — отчёт для студента вуза",
            f"Как оформить лабораторную по {subj} ({branch}): протокол, расчёты, вывод. Для студентов вуза.",
            f"Студенты ищут «лабораторная {subj} {branch}» перед защитой или сдачей в деканат.",
            cluster,
            h1,
        )

    reports = [
        ("otchet-po-laboratornoy-rabote-fizika", "Отчёт по лабораторной работе по физике", "phys"),
        ("otchet-po-laboratornoy-rabote-himiya", "Отчёт по лабораторной работе по химии", "chem"),
        ("otchet-po-laboratornoy-rabote-biologiya", "Отчёт по лабораторной работе по биологии", "bio"),
        ("titulnyy-list-laboratornoy-raboty", "Титульный лист лабораторной работы", "gost"),
        ("tablica-v-laboratornoy-rabote", "Таблица в лабораторной работе: как оформить", "gost"),
        ("grafik-v-laboratornoy-rabote", "График в лабораторной работе", "math"),
        ("spisok-literatury-laboratornaya", "Список литературы к лабораторной", "gost"),
        ("teoreticheskaya-chast-laboratornoy", "Теоретическая часть лабораторной", "lab"),
        ("prakticheskaya-chast-laboratornoy", "Практическая часть лабораторной", "lab"),
        ("oborudovanie-v-laboratornoy", "Оборудование в лабораторной работе", "lab"),
    ]
    for slug, h1, cluster in reports:
        add(
            slug,
            h1,
            f"{h1}: пример и требования",
            f"{h1} — структура, типичные требования кафедры и чек-лист для студента.",
            f"Запрос «{h1.lower()}» часто встречается в Вордстате у школьников и студентов.",
            cluster,
            h1,
        )

    academic = [
        ("kурсовaya-rabota-oformlenie", "Оформление курсовой работы", "gost", "курсовая работа"),
        ("referat-oformlenie-student", "Оформление реферата студента", "gost", "реферат"),
        ("doklad-studentu-kak-napisat", "Как написать доклад студенту", "school", "доклад"),
        ("esse-shkola-struktura", "Эссе в школе: структура", "school", "эссе"),
        ("kontrolnaya-rabota-oformlenie", "Оформление контрольной работы", "school", "контрольная"),
        ("samostoyatelnaya-rabota-student", "Самостоятельная работа студента", "school", "самостоятельная работа"),
        ("prakticheskaya-rabota-student", "Практическая работа студента", "lab", "практическая работа"),
        ("nachertatelnaya-geometriya", "Начертательная геометрия: оформление", "math", "начертательная геометрия"),
        ("inzhenernaya-grafika", "Инженерная графика: оформление", "math", "инженерная графика"),
        ("vkr-oformlenie", "Оформление ВКР", "vkr", "ВКР"),
        ("diplomnaya-rabota-struktura", "Дипломная работа: структура", "vkr", "дипломная"),
        ("zashita-diploma-prezentaciya", "Защита диплома: презентация", "slides", "защита диплома"),
        ("prezentaciya-k-laboratornoy", "Презентация к лабораторной", "slides", "презентация к лабораторной"),
        ("zashita-laboratornoy-vuz", "Защита лабораторной в вузе", "slides", "защита лабораторной"),
        ("otchet-nir-student", "Отчёт по НИР студента", "vkr", "НИР"),
        ("annotaciya-k-rabote", "Аннотация к учебной работе", "gost", "аннотация"),
        ("vvedenie-kursovoy", "Введение курсовой работы", "gost", "введение курсовой"),
        ("zaklyuchenie-kursovoy", "Заключение курсовой работы", "gost", "заключение курсовой"),
        ("plan-kursovoy-raboty", "План курсовой работы", "gost", "план курсовой"),
        ("spisok-istochnikov-gost", "Список источников по ГОСТ", "gost", "список источников"),
    ]
    for slug, h1, cluster, plain in academic:
        slug = slug.replace("kурсовaya", "kursovaya")
        add(
            slug,
            h1,
            f"{h1}: требования и пример",
            f"{h1} для школьника или студента: структура, объём, типичные ошибки.",
            f"Тема «{plain}» — частый запрос в учебной выдаче.",
            cluster,
            plain,
        )

    ege_oge = [
        ("ege-fizika-laboratoriya", "ЕГЭ физика: лабораторные задания", "phys"),
        ("ege-himiya-praktikum", "ЕГЭ химия: практикум", "chem"),
        ("oge-fizika-opyty", "ОГЭ физика: опыты", "phys"),
        ("oge-himiya-opyty", "ОГЭ химия: опыты", "chem"),
        ("fizika-ege-grafiki", "Графики в заданиях ЕГЭ по физике", "math"),
        ("himiya-ege-raschety", "Расчёты ЕГЭ по химии", "chem"),
    ]
    for slug, h1, cluster in ege_oge:
        add(
            slug,
            h1,
            f"{h1} — подготовка и оформление",
            f"{h1}: как записывать опыты, оформлять расчёты и не терять баллы.",
            f"Выпускники ищут «{h1.lower()}» перед экзаменом.",
            cluster,
            h1,
        )

    digital_topics = [
        ("elektronnyy-zhurnal-shkola", "Электронный журнал в школе", "digital"),
        ("dnevnik-laboratornyh-opytov", "Дневник лабораторных опытов", "lab"),
        ("foto-tetradi-v-otchet", "Фото тетради в отчёт по лабораторной", "digital"),
        ("perenos-zapisey-v-word", "Перенос записей лабораторной в Word", "digital"),
        ("onlayn-laboratornyy-zhurnal", "Онлайн лабораторный журнал", "digital"),
        ("zhurnal-praktikanta", "Журнал практиканта: что писать", "lab"),
        ("otchet-po-praktike-student", "Отчёт по практике студента", "vkr"),
        ("dnevnik-praktiki", "Дневник практики студента", "lab"),
        ("uchebnyy-eksperiment-zapis", "Учебный эксперимент: как записывать", "lab"),
        ("laboratornyy-praktikum-vuz", "Лабораторный практикум в вузе", "lab"),
    ]
    for slug, h1, cluster in digital_topics:
        add(
            slug,
            h1,
            f"{h1} для студента",
            f"{h1}: организация записей, отчёт и советы преподавателей.",
            f"Запросы про «{h1.lower()}» растут у студентов и колледжей.",
            cluster,
            h1,
        )

  # pad to target 85 new
    fillers = [
        ("pogreshnost-izmereniy-shkola", "Погрешность измерений в школе", "math", "погрешность измерений"),
        ("obrabotka-rezultatov-laboratornoy", "Обработка результатов лабораторной", "math", "обработка результатов"),
        ("linearizaciya-grafika", "Линеаризация графика в лабораторной", "math", "линеаризация"),
        ("opredelenie-plotnosti", "Определение плотности: лабораторная", "phys", "плотность"),
        ("opredelenie-viskoznosti", "Вязкость жидкости: лабораторная", "phys", "вязкость"),
        ("elektroliz-laboratornaya", "Электролиз: лабораторная работа", "chem", "электролиз"),
        ("okislitelno-vosstanovitelnye", "ОВР: лабораторная по химии", "chem", "ОВР"),
        ("mikroskop-laboratornaya", "Работа с микроскопом: лабораторная", "bio", "микроскоп"),
        ("kлеточная-структura-bio", "Клеточная структура: лабораторная", "bio", "клетка"),
        ("genetika-laboratornaya", "Генетика: лабораторная работа", "bio", "генетика"),
    ]
    for slug, h1, cluster, plain in fillers:
        slug = slug.replace("kлеточная-структura", "kletochnaya-struktura-bio")
        add(
            slug,
            h1,
            f"{h1} — отчёт и оформление",
            f"{h1}: цель, ход, таблица, вывод. Чек-лист перед сдачей.",
            f"Учебный запрос «{plain}» встречается в школьной и вузовской тематике.",
            cluster,
            h1,
        )

    return topics[:85]


def copy_heroes(clusters_dir: Path) -> int:
    STATIC_DIR.mkdir(parents=True, exist_ok=True)
    copied_clusters = 0
    for name in CLUSTER_HERO.values():
        src = clusters_dir / name
        if not src.is_file():
            print(f"missing cluster asset: {src}", file=sys.stderr)
            continue
        shutil.copy2(src, STATIC_DIR / name)
        copied_clusters += 1

    topics = build_topics()
    per_slug = 0
    for t in topics:
        cluster_file = CLUSTER_HERO[t["cluster"]]
        src = STATIC_DIR / cluster_file
        dest = STATIC_DIR / t["hero_image"]
        if not src.is_file():
            continue
        shutil.copy2(src, dest)
        per_slug += 1
    print(f"cluster_jpgs={copied_clusters} per_slug_heroes={per_slug} static={STATIC_DIR}")
    return per_slug


def main() -> None:
    topics = build_topics()
    manifest: dict[str, dict] = {}
    for t in topics:
        path = GUIDE_DIR / f"{t['slug']}-body.html"
        if not path.is_file():
            path.write_text(body_html(t), encoding="utf-8")
        entry = {k: v for k, v in t.items() if k not in ("focus", "title_plain", "cluster", "cluster_hero")}
        manifest[t["slug"]] = entry

    MANIFEST.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(
        f"topics={len(topics)} manifest={MANIFEST} existing_guides={len(EXISTING_SLUGS)} "
        f"total_site={len(topics) + len(EXISTING_SLUGS)}; "
        "run: python3 scripts/build_wordstat_publish_schedule.py --start YYYY-MM-DD"
    )


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "heroes":
        assets = Path(sys.argv[2]) if len(sys.argv) > 2 else DEFAULT_CLUSTER_ASSETS
        copy_heroes(assets)
    else:
        main()