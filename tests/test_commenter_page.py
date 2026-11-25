from blog_auto.commenter.page import post_text


def _line(text: str) -> dict[str, object]:
    return {"text": text, "classes": "se-text-paragraph se-text-paragraph-align-left", "visualLines": 1}


def test_post_text_joins_paragraph_and_table_lines_and_drops_empty_ones() -> None:
    data = {
        "containerCount": 1,
        "title": "  [대구 삼덕동 맛집]\n우기집 ",
        "components": [
            {"classes": "se-component se-text", "lines": [_line("오늘은 우기집 후기"), _line("​")]},
            {"classes": "se-component se-image", "lines": [{"text": "", "inlineImage": True}]},
            {"classes": "se-component se-table", "lines": [], "cells": ["메뉴", "가격"]},
        ],
    }

    title, body, readable = post_text(data)

    assert (title, body, readable) == ("[대구 삼덕동 맛집] 우기집", "오늘은 우기집 후기\n메뉴\n가격", True)


def test_post_without_exactly_one_editor_body_is_unreadable() -> None:
    assert post_text({"containerCount": 0, "title": None, "components": []}) == ("", "", False)
