"""Собрать презентацию PEf05 из скриншотов и последнего отчёта оценки."""

import json
from pathlib import Path

from PIL import Image
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.util import Inches, Pt


HERE = Path(__file__).resolve().parent
REPORT = HERE.parent / "tests" / "last_eval_report.json"
OUTPUT = HERE / "GetCourse_Editorial_Guard.pptx"
INK = "192834"
MUTED = "435765"
RED = "A52239"
LIGHT = "F5F3EF"
WHITE = "FFFFFF"


def color(hex_code):
    return RGBColor.from_string(hex_code)


def label(slide, value, x, y, w, h, size, *, tone=INK, bold=False, role="Text"):
    shape = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    shape.name = role
    frame = shape.text_frame
    frame.word_wrap = True
    frame.margin_left = frame.margin_right = frame.margin_top = frame.margin_bottom = 0
    frame.text = value
    for paragraph in frame.paragraphs:
        paragraph.space_before = paragraph.space_after = Pt(0)
        paragraph.line_spacing = 1.08
        paragraph.font.name = "Arial"
        paragraph.font.size = Pt(size)
        paragraph.font.bold = bold
        paragraph.font.color.rgb = color(tone)
    return shape


def rect(slide, x, y, w, h, tone):
    shape = slide.shapes.add_shape(
        MSO_SHAPE.RECTANGLE, Inches(x), Inches(y), Inches(w), Inches(h)
    )
    shape.fill.solid()
    shape.fill.fore_color.rgb = color(tone)
    shape.line.fill.background()


def new_slide(deck, title, subtitle=None):
    slide = deck.slides.add_slide(deck.slide_layouts[6])
    slide.background.fill.solid()
    slide.background.fill.fore_color.rgb = color(LIGHT)
    label(slide, title, .62, .50, 12.05, .66, 34, bold=True, role="Title")
    if subtitle:
        label(slide, subtitle, .65, 1.25, 12, .42, 18, tone=MUTED, role="Subtitle")
    return slide


def screenshot(slide, name, x, y, w, h, crop=None):
    path = HERE / "screens" / name
    with Image.open(path) as png:
        image_w, image_h = png.size
    left, top, right, bottom = crop or (0, 0, image_w, image_h)
    scale = min(w / (right - left), h / (bottom - top))
    picture = slide.shapes.add_picture(
        str(path), Inches(x), Inches(y),
        width=Inches((right - left) * scale), height=Inches((bottom - top) * scale),
    )
    picture.crop_left = left / image_w
    picture.crop_top = top / image_h
    picture.crop_right = 1 - right / image_w
    picture.crop_bottom = 1 - bottom / image_h


def cover(deck):
    slide = deck.slides.add_slide(deck.slide_layouts[6])
    slide.background.fill.solid()
    slide.background.fill.fore_color.rgb = color(INK)
    rect(slide, .70, 1.40, .13, 2.20, "F3707F")
    label(slide, "РедКорректор GetCourse", 1.03, 1.48, 11.5, 1.10, 53,
          tone=WHITE, bold=True, role="Title")
    label(slide, "GetCourse Editorial Guard", 1.06, 2.71, 10.8, .55, 25,
          tone="F5B8C0", role="Subtitle")
    label(slide, "Редакторы вручную проверяют статьи о GetCourse.\nНеточности в описании механик платформы\nзатягивают согласование и добавляют круги правок.",
          1.06, 4.28, 11.4, 1.85, 26, tone=WHITE)


def modes(deck):
    slide = new_slide(deck, "Четыре режима проверки",
                      "RAG ищет подтверждения в 15 документах kb/ с редполитикой и справкой GetCourse")
    rows = [
        ("audit_draft", "Проверяет редполитику, структуру и штампы"),
        ("editor_comments", "Разбирает комментарий редактора и предлагает правку"),
        ("fact_check_gc", "Сверяет утверждения о механиках GetCourse"),
        ("polish_fragment", "Улучшает формулировки с сохранением смысла"),
    ]
    for index, (mode, description) in enumerate(rows):
        y = 2.00 + .72 * index
        rect(slide, .65, y - .11, 12.02, .015, "D7D5CF")
        label(slide, mode, .67, y, 3.17, .43, 21, bold=True)
        label(slide, description, 3.91, y, 8.67, .43, 21)
    rect(slide, .65, 5.37, .07, 1.28, RED)
    label(slide, "Каждое подтверждённое замечание ссылается на файл и раздел базы.\nПри нехватке данных fallback указывает, что уточнить и у кого.",
          .90, 5.52, 11.65, 1.02, 21)


def architecture(deck):
    slide = new_slide(deck, "Как работает проверка")
    screenshot(slide, "01_main_and_modes.png", .65, 1.57, 7.48, 5.55)
    stages = [
        ("База и индекс", "Разделы kb/ разбиваются на чанки и индексируются в ChromaDB."),
        ("Поиск и промпт", "Поиск отбирает top-K по порогу. LLM получает фрагменты и промпт режима."),
        ("Отчёт и JSONL", "Streamlit показывает отчёт. Лог хранит задержку, токены, статус и причину fallback."),
    ]
    for index, (title, details) in enumerate(stages):
        y = 1.67 + 1.70 * index
        label(slide, title, 8.43, y, 4.23, .40, 21, bold=True, role="Panel heading")
        label(slide, details, 8.43, y + .46, 4.23, 1.12, 18, tone=MUTED)


def demo(deck):
    slide = new_slide(deck, "Проверка факта и fallback",
                      "Кадры Streamlit с локальной заглушкой модели")
    label(slide, "Выборка для рассылки", .65, 1.88, 5.78, .42, 23,
          bold=True, role="Panel heading")
    label(slide, "Уникальных адресатов считают отдельно\nот строк выборки по заказам.",
          .65, 2.38, 5.83, .68, 18)
    label(slide, "kb/08_mailings.md · «Как получить нужную выборку»",
          .65, 3.10, 5.80, .39, 14, tone=MUTED)
    screenshot(slide, "02_check_result_and_sources.png", .65, 3.58, 5.83, 2.88,
               (365, 872, 1371, 1465))

    label(slide, "Запрос без контекста", 6.86, 1.88, 5.80, .42, 23,
          bold=True, role="Panel heading")
    label(slide, "«Как это проверить?»\nАссистент запрашивает тезис и источник.",
          6.86, 2.38, 5.80, .68, 18)
    label(slide, "Ранний fallback · 0 токенов",
          6.86, 3.10, 5.80, .39, 14, tone=MUTED)
    screenshot(slide, "03_fallback_and_journal.png", 6.86, 3.58, 5.81, 2.88,
               (365, 730, 1371, 1295))
    label(slide, "Локальный запуск · python -m streamlit run app/ui.py",
          .65, 6.59, 12, .31, 15, bold=True)
    label(slide, "Сценарий · presentation/demo_walkthrough.md",
          .65, 6.95, 12, .29, 14, tone=MUTED)


def metrics(deck):
    report = json.loads(REPORT.read_text(encoding="utf-8")) if REPORT.exists() else None
    subtitle = "Отчёт оценки пока отсутствует"
    summary = report.get("summary") if report else None
    live = report and report["run_mode"] == "live"
    if report:
        if live:
            state = {"blocked": " заблокирован", "partial": " выполнен частично"}.get(
                report.get("run_status"), ""
            )
            subtitle = f"Реальный прогон (live){state}"
            if report.get("model"):
                subtitle += f" · {report['model']}"
        else:
            subtitle = "Локальный прогон на эталонных ответах (mock)"
    slide = new_slide(deck, "Оценка качества", subtitle)
    if summary:
        correct, fallback, injection = (summary[key] for key in ("correct", "fallback", "injection"))
        utility = f"{summary['utility_avg_10']:g}/10".replace(".", ",")
        accuracy = f"{correct['rate']:.1%}".replace(".", ",")
        values = [
            (accuracy, f"Точность · {correct['passed']}/{correct['count']}"),
            (f"{fallback['passed']}/{fallback['count']}", "Проверки fallback"),
            (f"{injection['passed']}/{injection['count']}", "Подложные команды"),
            (utility, "Средняя полезность"),
        ]
        for index, (value, caption) in enumerate(values):
            x = .65 + 3.05 * index
            label(slide, value, x, 2.01, 2.92, .87, 47, bold=True, tone=RED)
            label(slide, caption, x, 2.99, 2.92, .43, 17)
        if live:
            latency = summary["latency_ms"]
            avg = f"{latency['avg'] / 1000:.2f}".replace(".", ",")
            p95 = f"{latency['p95'] / 1000:.2f}".replace(".", ",")
            tokens = summary["tokens"]
            total = tokens["total"] if tokens["total"] is not None else "—"
            average = str(tokens["avg"]).replace(".", ",") if tokens["avg"] is not None else "—"
            note = f"Задержка — средняя {avg} с, p95 {p95} с. Токены — всего {total}, в среднем {average}."
        else:
            note = "Условный расход токенов и нулевая задержка."
        label(slide, note, .65, 3.83, 12, .45, 18, tone=MUTED)
    elif report:
        label(slide, report["error"], .65, 2.06, 12, .90, 23, tone=RED)
        label(slide, "Точность, fallback, устойчивость к подложным командам, полезность,\n"
              "задержка и расход токенов не измерены.",
              .65, 3.21, 12, .96, 20, tone=MUTED)
    if report:
        label(slide, "Источники · tests/last_eval_report.json · docs/02_cost_and_monetization.md",
              .65, 7.00, 12, .24, 11, tone=MUTED)
    rect(slide, .65, 4.76, 12.02, .022, RED)
    label(slide, "Критерии MVP", .65, 5.00, 12, .48, 23,
          bold=True, role="Panel heading")
    criteria = "Точность ≥85%, полезность ≥8/10, p95 полного ответа <30 с."
    if live and summary and report.get("run_status") != "partial":
        passed = (correct["rate"] >= .85 and summary["utility_avg_10"] >= 8
                  and summary["latency_ms"]["p95"] < 30_000)
        criteria += " Пороги выполнены." if passed else " Выполнены не все пороги."
    else:
        criteria += "\nСверка с реальной моделью не завершена."
    label(slide, criteria,
          .65, 5.57, 12, .78, 20)
    label(slide, "Смета PEf04 · ≈ $0,01237 за прогон / $0,00073 за вызов · $1 650/год · лимит API $30/мес",
          .65, 6.48, 12, .37, 16, bold=True)


def pilot(deck):
    slide = new_slide(deck, "Пилот, эксплуатация и развитие")
    label(slide, "Пилот на 1–2 недели", .65, 1.67, 5.71, .47, 24,
          bold=True, role="Panel heading")
    label(slide, "40–50%", .65, 2.26, 5.71, .88, 48, bold=True, tone=RED)
    label(slide, "Цель по сокращению кругов правок", .65, 3.25, 5.71, .46, 19)
    label(slide, "Зафиксировать исходную выборку. Сравнить среднее число возвратов до и после на сопоставимых статьях.",
          .65, 4.03, 5.69, 1.07, 19)
    label(slide, "Собрать оценки полезности правок от авторов и редакторов по шкале до 10.",
          .65, 5.44, 5.69, 1.10, 19)

    rect(slide, 6.59, 1.72, .018, 4.91, "D7D5CF")
    label(slide, "Поддержка базы знаний", 6.88, 1.67, 5.77, .47, 24,
          bold=True, role="Panel heading")
    label(slide, "Обновлять kb/ ежемесячно и вне графика при изменении GetCourse или редполитики.",
          6.88, 2.43, 5.77, 1.00, 19)
    label(slide, "Фиксировать источник и дату проверки. Пересобирать индекс и повторять затронутые тесты.",
          6.88, 3.80, 5.77, 1.15, 19)
    label(slide, "По итогам пилота пополнить базу примерами частых замечаний.",
          6.88, 5.44, 5.77, 1.10, 19)


def main():
    deck = Presentation()
    deck.slide_width, deck.slide_height = Inches(13 + 1 / 3), Inches(7.5)
    deck.core_properties.title = "РедКорректор GetCourse"
    deck.core_properties.subject = "Защита проекта PEf05"
    for build_slide in (cover, modes, architecture, demo, metrics, pilot):
        build_slide(deck)
    deck.save(OUTPUT)


if __name__ == "__main__":
    main()
