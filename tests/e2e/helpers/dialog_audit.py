"""Lexical block-scoped detector for native browser dialog calls (alert/confirm/prompt) in TS/TSX."""

from __future__ import annotations

_DIALOG_NAMES = frozenset({"alert", "confirm", "prompt"})
_GLOBAL_DIALOG_OBJS = frozenset({"window", "globalThis", "self"})
_DECL_KEYWORDS = frozenset({"const", "let", "var"})
_REGEX_PREV_PUNCT = frozenset({"(", "[", "{", ",", ";", ":", "=", "!", "?", "&", "|", "~", "^", "+", "-", "*"})
_REGEX_PREV_IDS = frozenset({"return", "case", "throw", "in", "of", "typeof", "void", "delete", "new"})


def _can_start_regex(tokens: list[tuple[str, str]]) -> bool:
    if not tokens:
        return True
    kind, val = tokens[-1]
    if kind == "punct":
        return val in _REGEX_PREV_PUNCT
    return kind == "id" and val in _REGEX_PREV_IDS


def _tokenize_ts(src: str) -> list[tuple[str, str]]:
    """Minimal JS/TS/TSX tokenizer yielding (kind, value) while skipping comments, strings, and regexes."""
    tokens: list[tuple[str, str]] = []
    n = len(src)
    i = 0
    template_brace_depths: list[int] = []

    def skip_template(pos: int) -> int:
        while pos < n:
            ch = src[pos]
            if ch == "\\":
                pos += 2
            elif ch == "`":
                return pos + 1
            elif ch == "$" and pos + 1 < n and src[pos + 1] == "{":
                template_brace_depths.append(0)
                tokens.append(("punct", "{"))
                return pos + 2
            else:
                pos += 1
        return pos

    while i < n:
        ch = src[i]
        if ch.isspace():
            i += 1
            continue
        if ch == "/" and i + 1 < n and src[i + 1] == "/":
            nl = src.find("\n", i + 2)
            i = n if nl == -1 else nl + 1
            continue
        if ch == "/" and i + 1 < n and src[i + 1] == "*":
            end = src.find("*/", i + 2)
            i = n if end == -1 else end + 2
            continue
        if ch == "/" and _can_start_regex(tokens):
            j = i + 1
            in_class = False
            closed = False
            while j < n and src[j] != "\n":
                c = src[j]
                if c == "\\":
                    j += 2
                    continue
                if c == "[":
                    in_class = True
                elif c == "]":
                    in_class = False
                elif c == "/" and not in_class:
                    j += 1
                    while j < n and src[j].isalpha():
                        j += 1
                    closed = True
                    break
                j += 1
            if closed:
                tokens.append(("regex", ""))
                i = j
                continue
        if ch in ("'", '"'):
            quote = ch
            i += 1
            while i < n and src[i] != "\n":
                if src[i] == "\\":
                    i += 2
                elif src[i] == quote:
                    i += 1
                    break
                else:
                    i += 1
            tokens.append(("str", ""))
            continue
        if ch == "`":
            tokens.append(("str", ""))
            i = skip_template(i + 1)
            continue
        if ch == "{" and template_brace_depths:
            template_brace_depths[-1] += 1
            tokens.append(("punct", "{"))
            i += 1
            continue
        if ch == "}" and template_brace_depths:
            if template_brace_depths[-1] == 0:
                template_brace_depths.pop()
                tokens.append(("punct", "}"))
                i = skip_template(i + 1)
                continue
            template_brace_depths[-1] -= 1
            tokens.append(("punct", "}"))
            i += 1
            continue
        if ch.isalpha() or ch in ("_", "$"):
            start = i
            i += 1
            while i < n and (src[i].isalnum() or src[i] in ("_", "$")):
                i += 1
            tokens.append(("id", src[start:i]))
            continue
        if ch == "?" and i + 1 < n and src[i + 1] == ".":
            tokens.append(("punct", "?."))
            i += 2
            continue
        tokens.append(("punct", ch))
        i += 1
    return tokens


def find_native_dialog_calls(src: str) -> list[str]:
    """Return global native dialog calls while scoping local alert/confirm/prompt declarations to their block."""
    tokens = _tokenize_ts(src)
    parents: list[int] = [-1]
    decls: list[set[str]] = [set()]
    tok_block: list[int] = []
    cur = 0
    n = len(tokens)

    for idx, (kind, val) in enumerate(tokens):
        if kind == "punct" and val == "{":
            new_id = len(parents)
            parents.append(cur)
            decls.append(set())
            cur = new_id
            tok_block.append(cur)
        elif kind == "punct" and val == "}":
            tok_block.append(cur)
            if parents[cur] != -1:
                cur = parents[cur]
        else:
            tok_block.append(cur)
            if cur > 0 and kind == "id" and val in _DIALOG_NAMES and idx > 0:
                prev_kind, prev_val = tokens[idx - 1]
                if prev_kind == "id" and (prev_val == "function" or prev_val in _DECL_KEYWORDS):
                    decls[cur].add(val)

    def has_local_decl(block_id: int, name: str) -> bool:
        b = block_id
        while b > 0:
            if name in decls[b]:
                return True
            b = parents[b]
        return False

    hits: list[str] = []
    for idx, (kind, val) in enumerate(tokens):
        if kind != "id" or val not in _DIALOG_NAMES:
            continue
        if idx + 1 >= n or tokens[idx + 1] != ("punct", "("):
            continue
        prev = tokens[idx - 1] if idx > 0 else ("", "")
        if prev == ("id", "function"):
            continue
        if prev[0] == "punct" and prev[1] in (".", "?."):
            obj = tokens[idx - 2] if idx >= 2 else ("", "")
            if obj[0] == "id" and obj[1] in _GLOBAL_DIALOG_OBJS:
                hits.append(f"{obj[1]}.{val}(")
            continue
        if has_local_decl(tok_block[idx], val):
            continue
        hits.append(f"{val}(")
    return hits
