"""Веб-интерфейс «РедКорректора GetCourse»."""

import json
from collections import deque

import streamlit as st

from app.index import DEFAULT_MIN_SCORE, KnowledgeIndex
from app.service import LOG_PATH, MAX_INPUT, MODES, review

MODE_LABELS = {
    "audit_draft": "Аудит черновика",
    "editor_comments": "Разбор комментариев редактора",
    "fact_check_gc": "Проверка фактов GetCourse",
    "polish_fragment": "Точечная редактура",
}
REASONS = {
    "invalid_input": "Проверьте входные данные.",
    "index_error": "Поиск по базе недоступен.",
    "no_context": "Поиск не нашёл фрагментов с заданной релевантностью.",
    "insufficient_evidence": "Для части выводов недостаточно подтверждений.",
    "model_error": "Вызов модели не удался. Проверьте настройки подключения.",
    "empty_model_answer": "Модель не вернула полный ответ.",
    "invalid_citations": "Ответ содержит ссылки на неподтверждённые разделы.",
    "missing_citations": "В ответе отсутствуют проверяемые ссылки.",
}


def show_report(result):
    reason = REASONS.get(result["reason"], "")
    if result["status"] == "fallback":
        st.warning(f"Сработал fallback. {reason}")
    elif result["status"] == "error":
        st.error(reason)
    st.markdown(result["answer"])

    st.subheader("Использованные источники")
    for source in result["sources"]:
        st.text(f"{source['file']} — «{source['section']}»")
    if not result["sources"]:
        st.caption("В отчёте нет проверенных ссылок на базу знаний.")

    if result["chunks"]:
        with st.expander(f"Найденные фрагменты ({len(result['chunks'])})"):
            for chunk in result["chunks"]:
                st.text(f"{chunk['file']} — «{chunk['section']}» · {chunk['score']:.3f}")
                st.text(chunk["text"])
    if result.get("log_warning"):
        st.warning(result["log_warning"])


def show_history():
    st.subheader("Последние 20 проверок")
    st.button("Обновить журнал")
    events = deque(maxlen=20)
    skipped = 0
    try:
        with LOG_PATH.open(encoding="utf-8", errors="replace") as log:
            for line in log:
                try:
                    event = json.loads(line)
                except ValueError:
                    skipped += 1
                    continue
                if isinstance(event, dict):
                    events.append(event)
    except FileNotFoundError:
        pass
    except OSError:
        st.error("Не удалось прочитать журнал.")
        return
    if skipped:
        st.warning(f"Пропущено повреждённых строк журнала: {skipped}.")
    if not events:
        st.info("Журнал пока пуст.")
        return

    rows = []
    for event in reversed(events):
        query = event.get("input", {})
        status = event.get("status")
        reason = event.get("reason")
        rows.append({
            "Время (UTC)": event.get("time"),
            "Режим": event.get("task_mode"),
            "Статус": {"ok": "Готово", "fallback": "Fallback", "error": "Ошибка"}.get(status, status),
            "Причина": REASONS.get(reason, reason),
            "Длительность (мс)": event.get("duration_ms"),
            "Токены входа": event.get("input_tokens"),
            "Токены ответа": event.get("output_tokens"),
            "Сводка": (
                f"Вход: {query.get('chars', '—')} симв., {query.get('lines', '—')} строк. "
                f"Ответ: {event.get('answer_chars', '—')} симв."
            ),
        })
    st.dataframe(rows, hide_index=True)


def main():
    st.set_page_config(page_title="РедКорректор GetCourse", layout="wide")
    st.title("РедКорректор GetCourse")

    with st.sidebar:
        st.header("Поиск по базе")
        top_k = st.slider("Число фрагментов (top-K)", 1, 10, 5)
        min_score = st.slider("Порог релевантности", 0.01, 1.0, DEFAULT_MIN_SCORE, 0.01)
        if st.button("Пересобрать индекс", help="Выполните после изменений в kb/."):
            try:
                with st.spinner("Обновляем индекс…"):
                    count = KnowledgeIndex().rebuild()
            except Exception as exc:
                st.error(f"Не удалось обновить индекс ({type(exc).__name__}).")
            else:
                st.success(f"Индекс обновлён. Фрагментов в базе: {count}.")

    check_tab, history_tab = st.tabs(["Проверка", "Журнал"])
    with check_tab:
        with st.form("review_form"):
            mode = st.selectbox("Режим", MODES, format_func=MODE_LABELS.__getitem__)
            text = st.text_area(
                "Текст или комментарий редактора", height=200,
                help="Для разбора комментария добавьте фрагмент статьи, к которому он относится.",
            )
            upload = st.file_uploader(
                "Или загрузите файл в UTF-8", type=["md", "txt"],
                help="Для одной проверки заполните поле или загрузите файл.",
            )
            submitted = st.form_submit_button("Проверить", type="primary")

        if submitted:
            st.session_state.pop("report", None)
            if upload is not None and text.strip():
                st.error("Выберите один способ ввода: текст или файл.")
            else:
                try:
                    if upload is not None:
                        text = upload.getvalue().decode("utf-8-sig")
                except UnicodeDecodeError:
                    st.error("Сохраните файл в кодировке UTF-8 и загрузите его снова.")
                else:
                    if not 0 < len(text.strip()) <= MAX_INPUT:
                        st.error(f"Введите текст длиной от 1 до {MAX_INPUT} символов.")
                    else:
                        with st.spinner("Проверяем текст…"):
                            st.session_state.report = review(
                                mode, text, top_k=top_k, min_score=min_score, include_chunks=True,
                            )

        if "report" in st.session_state:
            show_report(st.session_state.report)

    with history_tab:
        show_history()


if __name__ == "__main__":
    main()
