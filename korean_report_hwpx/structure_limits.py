"""Limits checked before structure normalization or rendering."""

import json

MAX_BYTES = 2 * 1024 * 1024
MAX_TEXT = 20_000
MAX_BLOCKS = 500


def validate_structure(structure, check_image=None):
    pending = [(structure, 0, 0)]
    blocks = images = nodes = text_bytes = 0
    while pending:
        value, depth, body_depth = pending.pop()
        nodes += 1
        if depth > 24 or body_depth > 5 or nodes > 60_000:
            raise ValueError("structure 중첩 깊이 또는 항목 수 상한 초과")
        if isinstance(value, str):
            if len(value) > MAX_TEXT:
                raise ValueError("structure 문자열 20,000자 상한 초과")
            text_bytes += len(value.encode("utf-8", "surrogatepass"))
            if text_bytes > MAX_BYTES:
                raise ValueError("structure 2 MiB 상한 초과")
        elif isinstance(value, dict):
            if len(value) > 500:
                raise ValueError("structure 객체 항목 수 상한 초과")
            if value.get("type") == "image":
                images += 1
                if check_image is not None:
                    check_image(value.get("path"))
                width = value.get("width_mm", 150)
                if type(width) not in (int, float) or not 10 <= width <= 200:
                    raise ValueError("image.width_mm는 10~200 사이 수치여야 함")
            if value.get("type") == "photos":
                # 사진 칸의 경로도 그림 블록과 같은 검사를 받는다(문서 종류와 무관하게).
                photos = value.get("items")
                if not isinstance(photos, list) or not all(isinstance(photo, dict) for photo in photos):
                    raise ValueError("photos.items는 객체 배열이어야 함")
                for photo in photos:
                    if photo.get("path") and photo.get("type") != "image":
                        images += 1
                        if check_image is not None:
                            check_image(photo["path"])
            for key, child in value.items():
                if isinstance(child, list):
                    if key == "body":
                        blocks += len(child)
                    if key == "appendix" and len(child) > 30:
                        raise ValueError("appendix 30개 상한 초과")
                    if key == "rows" and (len(child) > 200 or any(isinstance(row, list) and len(row) > 20 for row in child)):
                        raise ValueError("표 200행 × 20열 상한 초과")
                pending.extend(((key, depth + 1, body_depth),
                                (child, depth + 1, body_depth + (key == "body"))))
        elif isinstance(value, (list, tuple)):
            if len(value) > 4_000:
                raise ValueError("structure 배열 항목 수 상한 초과")
            pending.extend((child, depth + 1, body_depth) for child in value)
        if blocks > MAX_BLOCKS or images > 20:
            raise ValueError("structure 블록 500개 또는 이미지 20개 상한 초과")
    title = structure.get("title")
    if isinstance(title, str) and len(title) > 300:
        raise ValueError("title 300자 상한 초과")
    size = 0
    for chunk in json.JSONEncoder(ensure_ascii=False).iterencode(structure):
        size += len(chunk.encode("utf-8", "surrogatepass"))
        if size > MAX_BYTES:
            raise ValueError("structure 2 MiB 상한 초과")
