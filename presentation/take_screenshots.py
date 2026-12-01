"""Снять три кадра Streamlit с локальной заглушкой модели."""

import argparse
import os
import socket
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from urllib.error import URLError
from urllib.request import urlopen


SCRIPT = Path(__file__).resolve()
ROOT = SCRIPT.parents[1]
SCREENS = SCRIPT.parent / "screens"
EXAMPLE = (
    "В рассылке GetCourse число строк в выборке по заказам "
    "показывает количество уникальных адресатов."
)


def run_demo_app(data_dir):
    sys.path.insert(0, str(ROOT))
    from chromadb import EphemeralClient

    from app import service, ui
    from app.index import KnowledgeIndex

    class DemoIndex(KnowledgeIndex):
        def __init__(self):
            self.client = EphemeralClient()

    log_path = data_dir / "requests.jsonl"
    review = service.review

    def demo_answer(_mode, _text, chunks):
        source = chunks[0]
        return (
            "## Краткий вердикт\nДемонстрационный отчёт. Утверждение требует правки.\n\n"
            "## Замечания\nУ одного пользователя может быть несколько заказов. "
            f"Источник: {source['file']} — «{source['section']}».\n\n"
            "## Предложенная правка\nЧисло строк показывает количество заказов "
            "в выборке. Уникальных адресатов подсчитайте отдельно.\n\n"
            "## Недостающие факты и вопросы\n"
            "Проверьте тестовый сценарий с двумя заказами одного пользователя.",
            {},
        )

    def demo_review(*args, **kwargs):
        return review(*args, index=index, log_path=log_path, **kwargs)

    # Streamlit выполняет этот файл заново при каждом взаимодействии.
    if "demo_index" not in ui.st.session_state:
        index = DemoIndex()
        index.rebuild()
        ui.st.session_state.demo_index = index
    index = ui.st.session_state.demo_index
    service.generate = demo_answer
    ui.review = demo_review
    ui.LOG_PATH = log_path
    ui.KnowledgeIndex = lambda: index
    ui.main()


def wait_for_streamlit(process, url):
    deadline = monotonic() + 45
    while monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError("Streamlit завершился до запуска интерфейса.")
        try:
            with urlopen(f"{url}/_stcore/health", timeout=1) as response:
                if response.status == 200:
                    return
        except (URLError, TimeoutError):
            sleep(0.2)
    raise RuntimeError("Streamlit не запустился за 45 секунд.")


def take_screenshots(page, url, output):
    from playwright.sync_api import expect

    expect.set_options(timeout=30_000)
    page.goto(url)
    expect(page.get_by_role("heading", name="РедКорректор GetCourse")).to_be_visible()
    expect(page.get_by_role("slider", name="Порог релевантности")).to_be_visible()
    mode = page.get_by_role("combobox")
    mode.click()
    fact_check = page.get_by_role("option", name="Проверка фактов GetCourse")
    expect(fact_check).to_be_visible()
    page.screenshot(path=output / "01_main_and_modes.png")
    fact_check.click()

    # Один фрагмент делает ссылку и её содержимое обозримыми в одном кадре.
    page.get_by_role("slider", name="Число фрагментов (top-K)").press("Home")
    text = page.get_by_role("textbox", name="Текст или комментарий редактора")
    submit = page.get_by_role("button", name="Проверить", exact=True)
    text.fill(EXAMPLE)
    submit.click()
    expect(page.get_by_text("Демонстрационный отчёт.", exact=False)).to_be_visible()
    expect(page.get_by_text("kb/08_mailings.md — «Как получить нужную выборку»", exact=True)).to_be_visible()
    page.get_by_text("Найденные фрагменты (1)", exact=True).click()
    expect(page.get_by_text("Рассылка в GetCourse задаёт сообщение", exact=False)).to_be_visible()
    page.add_style_tag(content='[data-testid="stText"] pre { white-space: pre-wrap; }')
    page.set_viewport_size({"width": 1440, "height": 1560})
    page.evaluate("window.scrollTo(0, 0)")
    page.screenshot(path=output / "02_check_result_and_sources.png")

    text.fill("Как это проверить?")
    submit.click()
    expect(page.get_by_text("Сработал fallback.", exact=False)).to_be_visible()
    expect(page.get_by_text("Правка отложена до проверки.", exact=True)).to_be_visible()
    page.set_viewport_size({"width": 1440, "height": 1420})
    page.evaluate("window.scrollTo(0, 0)")
    page.screenshot(path=output / "03_fallback_and_journal.png")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--channel", choices=("chrome", "msedge"), help="Использовать установленный браузер")
    args = parser.parse_args()
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        parser.exit(1, "Установите зависимости: python -m pip install -r requirements.txt\n")

    with TemporaryDirectory(prefix="red-corrector-") as directory:
        data_dir = Path(directory)
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            port = listener.getsockname()[1]
        env = os.environ.copy()
        env.pop("OPENAI_API_KEY", None)
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        command = [
            sys.executable, "-m", "streamlit", "run", str(SCRIPT),
            "--server.address=127.0.0.1", f"--server.port={port}",
            "--server.headless=true", "--browser.gatherUsageStats=false",
            "--theme.base=light", "--", "--demo-app", str(data_dir),
        ]
        process = subprocess.Popen(command, cwd=ROOT, env=env)
        try:
            url = f"http://127.0.0.1:{port}"
            wait_for_streamlit(process, url)
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(channel=args.channel)
                try:
                    page = browser.new_page(viewport={"width": 1440, "height": 950}, locale="ru-RU")
                    page.set_default_timeout(20_000)
                    take_screenshots(page, url, data_dir)
                finally:
                    browser.close()
            SCREENS.mkdir(exist_ok=True)
            for screenshot in sorted(data_dir.glob("*.png")):
                (SCREENS / screenshot.name).write_bytes(screenshot.read_bytes())
                print(SCREENS / screenshot.name)
        finally:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--demo-app":
        run_demo_app(Path(sys.argv[2]))
    else:
        main()
