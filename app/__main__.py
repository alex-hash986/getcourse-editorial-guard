"""Команды индексации, поиска и проверки текста."""

import argparse
import json
import sys
from pathlib import Path

from .index import DEFAULT_MIN_SCORE, INDEX_PATH, KnowledgeIndex
from .service import MODES, review


def main():
    parser = argparse.ArgumentParser(
        description=__doc__,
        epilog="Для ask задайте OPENAI_API_KEY. Дополнительно доступны OPENAI_BASE_URL и OPENAI_MODEL.",
    )
    parser.add_argument("--index-dir", type=Path, default=INDEX_PATH)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("index", help="Собрать или обновить индекс")
    search = commands.add_parser("search", help="Проверить поиск без вызова модели")
    search.add_argument("text")
    ask = commands.add_parser("ask", help="Проверить текст с помощью модели")
    ask.add_argument("mode", choices=MODES)
    inputs = ask.add_mutually_exclusive_group(required=True)
    inputs.add_argument("--text")
    inputs.add_argument("--file", type=Path)
    for command in (search, ask):
        command.add_argument("--top-k", type=int, default=5, choices=range(1, 11))
        command.add_argument("--min-score", type=float, default=DEFAULT_MIN_SCORE)
    args = parser.parse_args()

    try:
        if args.command == "index":
            result = {"indexed_chunks": KnowledgeIndex(args.index_dir).rebuild()}
        elif not 0 < args.min_score <= 1:
            parser.error("--min-score должен быть больше 0 и до 1")
        elif args.command == "search":
            result = KnowledgeIndex(args.index_dir).search(
                args.text, top_k=args.top_k, min_score=args.min_score
            )
        else:
            text = args.text if args.file is None else args.file.read_text(encoding="utf-8-sig")
            result = review(
                args.mode, text, index=KnowledgeIndex(args.index_dir),
                top_k=args.top_k, min_score=args.min_score,
            )
    except Exception as exc:
        print(f"Не удалось выполнить команду ({type(exc).__name__}).", file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if args.command == "ask" and (
        result["status"] == "error" or result["reason"] in
        {"model_error", "empty_model_answer", "invalid_citations", "missing_citations"}
    ):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
