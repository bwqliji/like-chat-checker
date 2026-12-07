"""OCR helper for Instagram-like screenshot lists.

Tesseract is deliberately used as a local, free OCR engine. OCR is imperfect:
the bot stores evidence and marks uncertain matches for admin review instead of
claiming a guaranteed Instagram API result.
"""
import re
from pathlib import Path
from difflib import SequenceMatcher

try:
    import pytesseract
    from PIL import Image, ImageOps, ImageEnhance
    from pytesseract import Output
    OCR_AVAILABLE = True
except ImportError:
    OCR_AVAILABLE = False

HANDLE_RE = re.compile(r"(?<![A-Za-z0-9._])@?([A-Za-z0-9._]{2,30})(?![A-Za-z0-9._])")
UI_WORDS = {
    "instagram", "following", "followers", "follow", "message", "requested",
    "suggested", "search", "posts", "reels", "done", "cancel", "likes",
    "liked", "comment", "comments", "share", "view", "more", "people",
    "profile", "close", "back", "see", "all", "your", "and", "the"
}

def normalize(value: str) -> str:
    return value.strip().lstrip("@").lower().replace(" ", "")

def read_image_text(path: str) -> str:
    if not OCR_AVAILABLE:
        raise RuntimeError("OCR dependencies are not installed.")
    image = Image.open(path).convert("RGB")
    # Upscale small phone screenshots and improve contrast before OCR.
    if image.width < 1400:
        scale = min(2.0, 1400 / image.width)
        image = image.resize((int(image.width * scale), int(image.height * scale)))
    image = ImageOps.grayscale(image)
    image = ImageEnhance.Contrast(image).enhance(1.7)
    return pytesseract.image_to_string(image, lang="eng", config="--oem 3 --psm 11")

def extract_candidates(text: str) -> set[str]:
    result = set()
    for match in HANDLE_RE.finditer(text):
        candidate = normalize(match.group(1)).strip("._")
        if candidate and candidate not in UI_WORDS and not candidate.isdigit():
            result.add(candidate)
    return result

def match_roster(ocr_text: str, roster: list[str]) -> tuple[set[str], dict[str, str]]:
    seen = extract_candidates(ocr_text)
    matched, uncertain = set(), {}
    normalized = {normalize(nick): nick for nick in roster}
    for nick_norm, original in normalized.items():
        if nick_norm in seen:
            matched.add(original)
            continue
        best = max(((SequenceMatcher(None, nick_norm, item).ratio(), item) for item in seen), default=(0, ""))
        if best[0] >= 0.86 and best[1]:
            uncertain[original] = best[1]
    return matched, uncertain
