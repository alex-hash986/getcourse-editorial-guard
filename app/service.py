"""Проверка текста и локальный журнал проверок."""

import json
import os
from datetime import datetime, timezone
from time import perf_counter
from uuid import uuid4

from openai import APIConnectionError, APIStatusError, OpenAIError

from .index import DEFAULT_MIN_SCORE, ROOT, KnowledgeIndex
from .llm import FALLBACK, cited_sources, generate

MODES = ("audit_draft", "editor_comments", "fact_check_gc", "polish_fragment")
LOG_PATH = ROOT / "app" / "logs" / "requests.jsonl"
MAX_INPUT = 16000


def _report(message, question):
    return (
        f"## Краткий вердикт\n{message}\n\n"
        "## Замечания\nРезультат проверки пока отсутствует.\n\n"
        "## Предложенная правка\nПравка отложена до проверки.\n\n"
        f"## Недостающие факты и вопросы\n{question}"
    )


def review(
    task_mode, user_input, *, index=None, top_k=5, min_score=DEFAULT_MIN_SCORE,
    log_path=LOG_PATH, include_chunks=False,
):
    """Вернуть Markdown, процитированные источники и статус проверки."""
    started = perf_counter()
    timestamp = datetime.now(timezone.utc).isoformat()
    answer, sources, usage = "", [], {}
    chunks = []
    error_type = None
    error_details = {}
    status, reason = "fallback", None
    query = user_input.strip()

    if task_mode not in MODES or not query or len(query) > MAX_INPUT:
        status, reason = "error", "invalid_input"
        answer = _report(
            "Проверьте входные данные.",
            f"Выберите режим из {', '.join(MODES)} и передайте текст до {MAX_INPUT} символов.",
        )
    else:
        try:
            chunks = (index if index is not None else KnowledgeIndex()).search(
                query, top_k=top_k, min_score=min_score
            )
        except Exception as exc:
            # Ошибка хранилища не должна превращаться в неподтверждённый ответ модели.
            error_type = type(exc).__name__
            status, reason = "error", "index_error"
            answer = _report("Поиск по базе сейчас недоступен.", "Проверьте индекс и повторите запрос.")
        if not answer and not chunks:
            reason = "no_context"
            answer = _report(
                f"{FALLBACK} для проверки переданного текста.",
                "Автору следует выделить спорное утверждение и предоставить источник. "
                "Для механики платформы попросите специалиста по GetCourse сверить условия и результат.",
            )
        if chunks:
            try:
                answer, usage = generate(task_mode, query, chunks)
                if not answer:
                    reason = "empty_model_answer"
                else:
                    sources = cited_sources(answer, chunks)
                    if FALLBACK in answer:
                        reason = "insufficient_evidence"
                    elif sources or "Правило из запроса" in answer:
                        status = "ok"
                    else:
                        reason = "missing_citations"
            except (OpenAIError, OSError) as exc:
                error_type = type(exc).__name__
                reason = "model_error"
                # Сырые сообщения SDK могут содержать ключ или адрес сервера.
                if isinstance(exc, APIStatusError):
                    error_details["http_status"] = exc.status_code
                if isinstance(exc, APIConnectionError) and exc.__cause__ is not None:
                    cause = exc.__cause__
                    while cause.__cause__ is not None:
                        cause = cause.__cause__
                    code = getattr(cause, "winerror", None) or getattr(cause, "errno", None)
                    error_details["connection_error"] = (
                        f"{type(cause).__name__} ({code})" if isinstance(code, int)
                        else type(cause).__name__
                    )
            except ValueError as exc:
                error_type = type(exc).__name__
                reason = "invalid_citations"

            if reason and reason != "insufficient_evidence":
                sources = []
                answer = _report(
                    "Модель не вернула ответ с проверяемыми источниками.",
                    "Проверьте настройки модели или уточните запрос и повторите проверку.",
                )

    result = {"answer": answer, "sources": sources, "status": status, "reason": reason}
    if include_chunks:
        result["chunks"] = chunks
    event = {
        "request_id": str(uuid4()),
        "time": timestamp,
        "task_mode": task_mode if task_mode in MODES else "unknown",
        "input": {"chars": len(query), "lines": len(query.splitlines())},
        "answer_chars": len(answer),
        "sources": sources,
        "status": status,
        "reason": reason,
        "duration_ms": round((perf_counter() - started) * 1000),
        "model": os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
        "input_tokens": usage.get("input_tokens"),
        "output_tokens": usage.get("output_tokens"),
        "error_type": error_type,
        **error_details,
    }
    try:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        with log_path.open("a", encoding="utf-8") as log:
            log.write(json.dumps(event, ensure_ascii=False) + "\n")
    except OSError:
        result["log_warning"] = "Не удалось записать проверку в журнал."
    return result
