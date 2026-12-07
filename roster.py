"""Safe parsing and validation of admin-entered participant rosters."""

def _clean(value):
    return value.strip().strip("|").strip().lstrip("@").strip()


def _check_unique_nicks(rows, line_numbers):
    seen = {}
    errors = []
    for row, line_no in zip(rows, line_numbers):
        nick = row[0]
        key = nick.casefold()
        if key in seen:
            errors.append(f"Строка {line_no}: повторный ник «{nick}» (уже есть в строке {seen[key]}).")
        else:
            seen[key] = line_no
    if errors:
        raise ValueError("\n".join(errors))


def parse_like_roster(text):
    rows, line_numbers, errors = [], [], []
    for line_no, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line:
            continue
        lowered = line.casefold()
        if any(lowered.endswith(marker) for marker in ("— rest", "- rest", "| rest", ", rest")):
            errors.append(f"Строка {line_no}: РЕСТ не указывается в начальном списке. Периоды РЕСТА вводятся в конце недели.")
            continue
        nick = _clean(line)
        if not nick:
            errors.append(f"Строка {line_no}: пустой ник.")
            continue
        if len(nick) > 64:
            errors.append(f"Строка {line_no}: ник длиннее 64 символов.")
            continue
        rows.append((nick, 0))
        line_numbers.append(line_no)
    if errors:
        raise ValueError("\n".join(errors))
    _check_unique_nicks(rows, line_numbers)
    return rows

def parse_subscription_roster(text):
    rows, line_numbers, errors = [], [], []
    for line_no, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line:
            continue
        parts = [part.strip() for part in line.split("|")]
        if len(parts) not in (3, 4):
            errors.append(f"Строка {line_no}: нужно 3 или 4 поля через |.")
            continue
        nick, source, target = (_clean(part) for part in parts[:3])
        privacy = parts[3].strip() if len(parts) == 4 and parts[3].strip() else "не указан"
        if not all((nick, source, target)):
            errors.append(f"Строка {line_no}: ник и оба аккаунта обязательны.")
            continue
        if any(len(part) > 64 for part in (nick, source, target)):
            errors.append(f"Строка {line_no}: одно из значений длиннее 64 символов.")
            continue
        if len(privacy) > 32:
            errors.append(f"Строка {line_no}: значение приватности длиннее 32 символов.")
            continue
        rows.append((nick, source, target, privacy))
        line_numbers.append(line_no)
    if errors:
        raise ValueError("\n".join(errors))
    _check_unique_nicks(rows, line_numbers)
    return rows
