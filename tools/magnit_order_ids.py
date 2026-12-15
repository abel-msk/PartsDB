#!/usr/bin/env python3
"""Выводит номера заказов со страницы отслеживания Магнита."""

import argparse
from pathlib import Path
import re
import sys


def extract_order_ids(texts):
    """Возвращает уникальные номера в порядке появления на странице."""
    order_id_pattern = re.compile(r"\b[A-Z]{3}[0-9]{9}\b")
    return list(
        dict.fromkeys(
            order_id for text in texts for order_id in order_id_pattern.findall(text)
        )
    )


def main():
    """Открывает страницу в отдельном профиле Chrome и выводит номера."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--login",
        action="store_true",
        help="дождаться ручного входа в Магнит и подтверждения в терминале",
    )
    args = parser.parse_args()

    try:
        from playwright.sync_api import Error, TimeoutError, sync_playwright
    except ImportError:
        print("Установите Playwright: python3 -m pip install playwright", file=sys.stderr)
        return 2

    profile_dir = Path.home() / "Library/Application Support/PartsDB/Magnit Chrome"
    try:
        with sync_playwright() as playwright:
            context = playwright.chromium.launch_persistent_context(
                profile_dir, channel="chrome", headless=False
            )
            try:
                page = context.pages[0] if context.pages else context.new_page()
                page.goto(
                    "https://c2c.magnit.ru/tracking?tab=post",
                    wait_until="domcontentloaded",
                )
                if args.login:
                    print(
                        "Войдите в Магнит в открывшемся Chrome. "
                        "Когда появятся заказы, нажмите Enter в терминале.",
                        file=sys.stderr,
                    )
                    input()

                elements = page.locator(".tracking-external-id")
                # Ждём заполненный номер, так как сайт может сначала показать пустой элемент.
                elements.filter(has_text=re.compile(r"\b[A-Z]{3}[0-9]{9}\b")).first.wait_for(
                    state="attached", timeout=30_000
                )
                order_ids = extract_order_ids(elements.all_inner_texts())
            finally:
                context.close()
    except TimeoutError:
        print(
            "За 30 секунд номера не появились. Если истекла сессия Магнита, "
            "запустите скрипт с --login.",
            file=sys.stderr,
        )
        return 1
    except Error as error:
        print(f"Ошибка Chrome: {error}", file=sys.stderr)
        return 2
    except (EOFError, KeyboardInterrupt):
        print("Сбор номеров прерван.", file=sys.stderr)
        return 2

    if not order_ids:
        print("На странице нет номеров формата AER016450800.", file=sys.stderr)
        return 1

    for order_id in order_ids:
        print(order_id)
    return 0


if __name__ == "__main__":
    sys.exit(main())
