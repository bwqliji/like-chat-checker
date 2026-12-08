"""OCR helpers for participant roster screenshots."""
import re
from ocr import read_image_text, extract_candidates

HANDLE = re.compile(r"@?[A-Za-z0-9._]{2,30}")

def read_like_roster_image(path):
    text = read_image_text(path)
    names = sorted(extract_candidates(text), key=str.casefold)
    if not names:
        raise ValueError("На скриншоте не удалось распознать ники. Пришли более чёткое изображение.")
    return names, text

def read_subscription_roster_image(path):
    text = read_image_text(path)
    rows = []
    for line in text.splitlines():
        values = [v.strip().lstrip("@").strip(".,:;()[]") for v in HANDLE.findall(line)]
        values = [v for v in values if v and not v.isdigit()]
        if len(values) >= 3:
            rows.append((values[0], values[1], values[2], "не используется"))
    # Remove duplicate rows but preserve order.
    unique = []
    seen = set()
    for row in rows:
        key = tuple(v.casefold() for v in row[:3])
        if key not in seen:
            seen.add(key); unique.append(row)
    if not unique:
        raise ValueError("Не удалось распознать строки с тремя значениями. На скриншоте должны быть ник участника, аккаунт для подписок и аккаунт для сбора подписок, видимые в одной строке.")
    return unique, text
