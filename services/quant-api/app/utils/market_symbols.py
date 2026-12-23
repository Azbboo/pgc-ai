"""Shared stock-code normalization for collection, search, charts and evidence."""


def normalize_symbol(raw: str, market: str = "CN_A") -> str:
    s = str(raw or "").strip().upper()
    if not s:
        return ""
    if market.strip().upper() == "US" or s.startswith("O:"):
        return s
    if len(s) == 8 and s[:2] in ("SH", "SZ", "BJ") and s[2:].isdigit():
        s = f"{s[2:]}.{s[:2]}"
    if "." in s:
        code_part, suffix = s.split(".", 1)
        if len(code_part) == 6 and code_part.isdigit():
            if code_part.startswith("92") and suffix == "SH":
                return f"{code_part}.BJ"
            if code_part.startswith("20") and suffix == "BJ":
                return f"{code_part}.SZ"
        return s
    if len(s) == 6 and s.isdigit():
        if s.startswith(("92", "8", "43")):
            return f"{s}.BJ"
        if s.startswith(("5", "6", "90")):
            return f"{s}.SH"
        if s.startswith(("0", "3", "15", "16", "18", "20")):
            return f"{s}.SZ"
        return f"{s}.BJ"
    return s
