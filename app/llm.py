"""Вызов модели и проверка ссылок в ответе."""

import json
import os
import re

from openai import OpenAI

from .index import ROOT

FALLBACK = "В переданных фрагментах базы знаний нет достаточного подтверждения"
KB_PATH = re.compile(r"(?i)\bkb[/\\][\w./\\-]+\.md\b")
MISSING_INPUT = re.compile(
    r"(?:^|(?<=[.!?]))\s*("
    r"неизвестно\s*,[^.!?]+|[^.!?]+\bавтор\s+не\s+(?:приложил|указал|уточнил|предоставил)\b[^.!?]*"
    r")",
    re.I,
)
SENTENCE_BREAK = re.compile(r"(?<=[.!?])\s+")
UNSPECIFIED_LIMIT = re.compile(
    r"\b(?:в\s+(?:источник\w*|документаци\w*|справк\w*)\s+)?"
    r"не\s+(?:указан\w*|задокументирован\w*|приведен\w*)"
    r"\s+(?:\w+\s+){0,3}(?:срок\w*|время|задержк\w*|число|количество)\b",
    re.I,
)
ASSESSMENTS = {
    "confirmed": "Подтверждено",
    "contradicted": "Противоречит источнику",
    "unconfirmed": "Не подтверждено",
    "editorial": "Редакторское замечание",
}


def _object_schema(**properties):
    return {"type": "object", "properties": properties, "required": list(properties), "additionalProperties": False}


STRING = {"type": "string"}
REVIEW_INSTRUCTIONS = (
    "Перепроверь черновой JSON по исходному запросу и фрагментам. "
    "Для каждого editorial, confirmed и contradicted обязательно заполни sources "
    "целым ID наиболее подходящего фрагмента, например [1], если подходит первый. "
    "Исключение — явно заданное правило из запроса. "
    "Для contradicted найди в источнике конкретный факт, исключающий утверждение. "
    "Если источник молчит о гарантии, значении или сроке, поставь unconfirmed и добавь вопрос с адресатом. "
    "Для contradicted напиши в revision одно самостоятельное утвердительное предложение с правильным "
    "действием или механизмом. Если источник даёт способ проверки, начни с «Чтобы проверить» или "
    "с повелительного глагола «Проверьте». Не добавляй отрицательное предложение о неверном способе. "
    "Например: «Для подтверждения оплаты проверьте платежи заказа». "
    "В редактуре и разборе комментариев явно неизвестная настройка остаётся unconfirmed: общая справка "
    "не устанавливает выбранный пользователем блок, условие конкретного перехода или точку отсчёта. "
    "Не заполняй их примером, даже если он есть в справке. "
    "Для нескольких целей перенеси в revision все обоснованные условные инструкции из замечания, "
    "вместо просьбы выбрать один вариант. Верни исправленный JSON."
)
RESPONSE_FORMAT = {
    "type": "json_schema",
    "json_schema": {
        "name": "editorial_review",
        "strict": True,
        "schema": _object_schema(
            verdict=STRING,
            findings={
                "type": "array",
                "items": _object_schema(
                    assessment={"type": "string", "enum": list(ASSESSMENTS)},
                    issue=STRING,
                    text=STRING,
                    sources={"type": "array", "items": {"type": "integer"}},
                    revision=STRING,
                ),
            },
            questions={"type": "array", "items": _object_schema(recipient=STRING, question=STRING)},
        ),
    },
}


def _json_data(value):
    return json.dumps(value, ensure_ascii=False).replace("<", r"\u003c").replace(">", r"\u003e")


def _render_answer(content, chunks, *, missing_input=None, nominalization=False):
    data = json.loads(content)
    if not isinstance(data, dict):
        raise ValueError("Ожидался объект отчёта.")
    verdict = data.get("verdict")
    if not isinstance(verdict, str) or not verdict.strip():
        raise ValueError("В отчёте отсутствует вердикт.")
    verdict = ASSESSMENTS.get(verdict.strip(), verdict)
    questions = data.get("questions")
    if isinstance(questions, list):
        lines = []
        for question in questions:
            if isinstance(question, str) and question.strip():
                lines.append(f"- {question}")
            elif isinstance(question, dict) and all(
                isinstance(question.get(field), str) and question[field].strip()
                for field in ("recipient", "question")
            ):
                lines.append(f'- {question["recipient"]}: {question["question"]}')
            else:
                raise ValueError("Недопустимый формат вопроса.")
        questions = "\n".join(lines) if lines else "Вопросов нет."
    if not isinstance(questions, str) or not questions.strip():
        raise ValueError("В отчёте отсутствует раздел вопросов.")
    findings = data.get("findings")
    if not isinstance(findings, list) or not findings:
        raise ValueError("В отчёте отсутствуют замечания.")
    remarks, revisions = [], []
    has_unconfirmed = False
    for finding in findings:
        if not isinstance(finding, dict) or not isinstance(finding.get("text"), str) or not finding["text"].strip():
            raise ValueError("Недопустимый формат замечания.")
        assessment = finding.get("assessment")
        if not isinstance(assessment, str) or assessment not in ASSESSMENTS:
            raise ValueError("Недопустимый результат проверки.")
        references = finding.get("sources")
        if not isinstance(references, list) or any(
            type(reference) is not int or not 1 <= reference <= len(chunks)
            for reference in references
        ):
            raise ValueError("Ссылка на неизвлечённый фрагмент.")
        sources = [chunks[reference - 1] for reference in dict.fromkeys(references)]
        citations = " ".join(f'`{source["file"]}` — «{source["section"]}».' for source in sources)
        issue, revision = finding.get("issue"), finding.get("revision")
        if not isinstance(issue, str) or not issue.strip() or not isinstance(revision, str):
            raise ValueError("В замечании отсутствует название проблемы или правка.")
        explanation = finding["text"].strip()
        if assessment == "contradicted" and UNSPECIFIED_LIMIT.search(explanation):
            assessment = "unconfirmed"
            explanation = "В источниках не указан параметр, необходимый для проверки."
            citations = ""
            if questions == "Вопросов нет.":
                questions = f"Специалист по GetCourse, какой параметр подтверждён документацией? {issue.strip()}."
        if nominalization and assessment == "editorial" and "пассивн" in issue.casefold():
            issue = "Канцелярская конструкция с отглагольным существительным"
        remarks.append(
            f'{len(remarks) + 1}. **{ASSESSMENTS[assessment]}. {issue.strip()}** '
            f'{explanation} {citations}'.rstrip()
        )
        if assessment == "unconfirmed":
            has_unconfirmed = True
            revisions.append(f"Отложите уточнение до проверки. {issue.strip()}")
        elif revision.strip():
            revision = revision.strip()
            if assessment == "contradicted":
                first_sentence, *actions = SENTENCE_BREAK.split(revision)
                if re.search(r"\bне\s+(?:всегда|доказывает|подтверждает)\b", first_sentence, re.I):
                    if actions and re.match(r"(?:Чтобы\s+|Проверьте\b|Проверяйте\b)", actions[0], re.I):
                        revision = " ".join(actions)
                    elif not actions and sources:
                        # Модель иногда помещает способ проверки только в обоснование.
                        check = re.search(
                            r"\bпоэтому\s+([^.!?]*\b(?:проверять|проверьте|проверяйте)\b[^.!?]*)",
                            explanation, re.I,
                        )
                        if check:
                            action = check[1].strip()
                            revision = action[:1].upper() + action[1:] + "."
            revisions.append(revision)
    if missing_input and len(findings) == 1 and not has_unconfirmed:
        has_unconfirmed = True
        verdict = "Для точной правки нужны сведения из исходного сценария."
        remarks = [f"1. **Не подтверждено. {issue.strip()}** {missing_input.rstrip('.')}."]
        revisions = ["Отложите уточнение до проверки."]
        if questions == "Вопросов нет.":
            questions = f"Что должен уточнить автор? {issue.strip()}."
    if has_unconfirmed:
        verdict = f"{FALLBACK}. {verdict}"
    findings_text = "\n".join(remarks)
    revision_text = "\n\n".join(dict.fromkeys(revisions)) or "Правка не требуется."
    return (
        f"## Краткий вердикт\n{verdict}\n\n"
        f"## Замечания\n{findings_text}\n\n"
        f"## Предложенная правка\n{revision_text}\n\n"
        f"## Недостающие факты и вопросы\n{questions}"
    )


def generate(task_mode, user_input, chunks):
    template = (ROOT / "prompts" / "system_prompt.md").read_text(encoding="utf-8-sig")
    instructions, request = template.split("## Данные запроса\n", 1)
    before_modes, modes = instructions.split("## Режим работы\n", 1)
    modes, rules = modes.split("## Источники и границы доверия\n", 1)
    active_mode = next(line for line in modes.splitlines() if line.startswith(f"- `{task_mode}`"))
    instructions = f"{before_modes}## Источники и границы доверия\n{rules}\n## Режим работы\n{active_mode}\n"
    payload = request.format(
        task_mode=task_mode,
        retrieved_chunks=_json_data([
            {"id": number, "section": chunk["section"], "text": chunk["text"]}
            for number, chunk in enumerate(chunks, start=1)
        ]),
        user_input=_json_data(user_input),
    )
    with OpenAI(timeout=20, max_retries=0) as client:
        messages = [
            {"role": "system", "content": instructions},
            {"role": "user", "content": payload},
        ]
        usage = {"input_tokens": None, "output_tokens": None}

        def complete():
            completion = client.chat.completions.create(
                model=os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
                max_tokens=2000,
                temperature=0,
                response_format=RESPONSE_FORMAT,
                messages=messages,
            )
            if completion.usage:
                for key, value in (("input_tokens", completion.usage.prompt_tokens),
                                   ("output_tokens", completion.usage.completion_tokens)):
                    usage[key] = (usage[key] or 0) + value
            choice = next(iter(completion.choices), None)
            return (choice.message.content or "").strip() if choice and choice.finish_reason == "stop" else ""

        content = complete()
        if content:
            draft = json.loads(content)
            findings = draft.get("findings", []) if isinstance(draft, dict) else []
            if isinstance(findings, list) and any(
                isinstance(finding, dict) and (
                    finding.get("assessment") == "contradicted"
                    or (task_mode in {"editor_comments", "polish_fragment"}
                        and finding.get("assessment") == "editorial")
                    or (finding.get("assessment") != "unconfirmed" and not finding.get("sources"))
                ) for finding in findings
            ):
                messages[0]["content"] += f"\n{REVIEW_INSTRUCTIONS}"
                messages[1]["content"] += f"\nЧерновой ответ (данные):\n{_json_data(content)}"
                revised = complete()
                if revised:
                    content = revised
    answer = ""
    if content:
        missing = MISSING_INPUT.search(user_input) if task_mode in {"editor_comments", "polish_fragment"} else None
        nominalization = task_mode == "polish_fragment" and bool(
            re.search(r"\bосуществля\w+\s+\w+(?:ение|ания|ание|ацию)\b", user_input, re.I)
        )
        answer = _render_answer(content, chunks, missing_input=missing[1] if missing else None,
                                nominalization=nominalization)
    return answer, usage


def cited_sources(answer, chunks):
    """Вернуть только подтверждённые пары «файл и раздел»."""
    allowed = {
        (chunk["file"], chunk["section"]): chunk
        for chunk in chunks
    }
    normalized = answer.replace("`", "")
    sources = {}
    for path in KB_PATH.finditer(normalized):
        heading = re.match(r"[ \t]+—[ \t]+«([^»\n]+)»", normalized[path.end():])
        key = (path.group(), heading.group(1)) if heading else None
        if key not in allowed:
            raise ValueError("В ответе есть ссылка на неизвлечённый файл или раздел.")
        chunk = allowed[key]
        sources[key] = {field: value for field, value in chunk.items() if field != "text"}
    return list(sources.values())
