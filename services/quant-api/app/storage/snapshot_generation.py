"""Committed OLAP changes, independent of query-cache invalidation. Caller owns the writer lock."""

from __future__ import annotations

import json
import re
from collections import Counter
from contextlib import contextmanager
from functools import lru_cache

import duckdb

_DML = {"INSERT", "UPDATE", "DELETE", "MERGE_INTO", "COPY"}
_TARGET = re.compile(r'\b(?:into|update|delete\s+from|copy)\s+([\w."]+)', re.I)
_SIDE_EFFECT = {"NEXTVAL", "QUERY", "QUERY_TABLE", "SETVAL"}
_WORD = re.compile(rb'[\w]+|[()]|"(?:[^"]|"")*"')


def _tokens(sql):
    # UTF-8 byte offsets. Only actual calls and SQL keywords have meaning here.
    raw = sql.encode()
    for pos, kind in duckdb.tokenize(sql):
        if kind.name == "comment":
            continue
        match = _WORD.match(raw, pos) if kind.name in {"keyword", "identifier", "operator"} else None
        if match:
            word = match[0].decode().upper()
            if word.startswith('"') and word[1:-1] in _SIDE_EFFECT:
                word = word[1:-1]
            yield word
        else:
            yield "<identifier>" if kind.name == "identifier" else ""


def _nested_writes(tokens):
    # A CTE body begins after '(' or after its own WITH list. Column names
    # like q(update) and sum(merge) have no DML target or clause.
    depth = 0
    for i in range(1, len(tokens) - 1):
        previous = tokens[i - 1]
        depth += (previous == "(") - (previous == ")")
        if not depth or previous not in ("(", ")"):
            continue
        word, following = tokens[i:i + 2]
        if word == "UPDATE" and following not in ("", "(", ")") and "SET" in tokens[i + 2:]:
            yield word
        if word == "DELETE" and following == "FROM":
            yield word
        if word in ("INSERT", "MERGE") and following in ("INTO", "OR"):
            yield word


_WRITERS = {"UPDATE": "UPDATE", "DELETE_OPERATOR": "DELETE", "INSERT": "INSERT",
            "BATCH_INSERT": "INSERT", "MERGE_INTO": "MERGE"}


def _nested_empty(conn):
    # CTEs can be inlined. Count every writer except the outer DML,
    # whose single Count row says nothing about the value of that count.
    try:
        profile = json.loads(conn.get_profiling_information())
        sql = profile["query"]["sql"]
        expected = Counter(_nested_writes(tuple(_tokens(sql))))
        pending = list(profile["operator"])
        outer = None
        if _effects(sql) != ("<cte>:read",) and "RETURNING" not in _outer_tokens(sql):
            outer = pending[0]
            while outer["type"] in {"RESULT_COLLECTOR", "CTE"}:
                outer = outer["children"][-1]
            if outer["type"] not in _WRITERS:
                return False
        while pending:
            node = pending.pop()
            op = node["type"]
            if node is not outer and op in _WRITERS:
                if node["intermediate_rows"] != 0:
                    return False
                expected[_WRITERS[op]] -= 1
            pending.extend(node.get("children", []))
        return bool(expected) and all(count <= 0 for count in expected.values())
    except (AttributeError, duckdb.Error, IndexError, KeyError, TypeError, ValueError):
        return False


@lru_cache(maxsize=512)
def _outer_tokens(sql):
    depth = 0
    words = set()
    for token in _tokens(sql):
        depth += (token == "(") - (token == ")")
        if not depth:
            words.add(token)
    return words


def _export(sql):
    depth = 0
    for token in _tokens(sql):
        if token == "(":
            depth += 1
        elif token == ")":
            depth -= 1
        elif not depth and token in ("TO", "FROM"):
            return token == "TO"
    return False


def _effect(statement):
    kind, sql = statement.type.name, statement.query
    if kind == "TRANSACTION":
        head = next(_tokens(sql), "")
        if head in {"BEGIN", "START"}:
            return "begin"
        if head in {"ROLLBACK", "ABORT"}:
            return "rollback"
        if head in {"COMMIT", "END"}:
            return "commit"
    tokens = tuple(_tokens(sql))
    if kind == "EXPLAIN" and "ANALYZE" not in tokens:
        return ""
    if any(word in _SIDE_EFFECT and following == "(" for word, following in zip(tokens, tokens[1:], strict=False)):
        return "dynamic"
    if any(_nested_writes(tokens)):
        if kind == "SELECT" or (kind == "COPY" and _export(sql)):
            return "<cte>:read"
        if kind in _DML:
            return "<cte>:" + kind.lower()
        return "dynamic"
    if kind in {"SET", "VARIABLE_SET", "PRAGMA", "SHOW", "RESET"}:
        return ""
    if kind == "CALL" and tuple(t for t in tokens if t) in {
        ("CHECKPOINT",), ("FORCE", "CHECKPOINT"), ("CALL", "CHECKPOINT", "(", ")"),
    }:
        return ""
    if kind == "SELECT" or (kind == "COPY" and _export(sql)):
        return ""
    if kind in _DML:
        match = _TARGET.search(sql)
        table = match[1].strip('"').lower() if match else "unknown"
        return f"{table}:{kind.lower()}"
    return "other:" + kind.lower()


@lru_cache(maxsize=512)
def _plan(sql):
    # Use DuckDB's statement boundaries, including quoted semicolons and comments.
    statements = duckdb.extract_statements(sql)
    if any(stmt.named_parameters for stmt in statements[:-1]):
        raise duckdb.NotImplementedException("Prepared parameters are only supported for the last statement")
    return tuple((stmt.query, _effect(stmt)) for stmt in statements)


def _effects(sql):
    return tuple(effect for _, effect in _plan(sql))


class _Prefetched:
    """Expose the changed-row count or first RETURNING row back to a fetch caller."""

    def __init__(self, cursor):
        self.description = cursor.description
        self._cursor = cursor
        self.first = cursor.fetchone()

    def fetchone(self):
        return self.first

    def fetchall(self):
        return [] if self.first is None else [self.first, *self._cursor.fetchall()]


class _Buffered:
    """Preserve a result while querying the same transaction's sequence state."""

    def __init__(self, cursor):
        self.description = cursor.description
        self.rows = iter(cursor.fetchall())

    def fetchone(self):
        return next(self.rows, None)

    def fetchall(self):
        return list(self.rows)


def _sequences(conn):
    return conn.execute(
        "SELECT sequence_oid, start_value, last_value FROM duckdb_sequences() WHERE NOT temporary ORDER BY 1"
    ).fetchall()


def _run_nested(conn, sql, params):
    # Leave caller-owned profiling alone and err on the side of publishing.
    if conn.execute("SELECT current_setting('enable_profiling')").fetchone()[0] is not None:
        return conn.execute(sql, params), True
    conn.execute("SET enable_profiling='no_output'")
    try:
        # Finish streaming plans before reading their counters.
        result = _Buffered(conn.execute(sql, params))
        return result, not _nested_empty(conn)
    finally:
        conn.disable_profiling()


def _needs_counts(kind, sql):
    if kind != "INSERT":
        return kind in {"UPDATE", "DELETE", "MERGE_INTO"}
    # Keep native batching for unconditional VALUES, including daily upserts.
    words = _outer_tokens(sql)
    return "VALUES" not in words or bool(
        words & {"IGNORE", "NOTHING", "WHERE", "RETURNING", "SELECT", "FROM", "LIMIT", "OFFSET"}
    )


def _matched(conn, sql, args, kind, nested):
    # DuckDB executemany only exposes the last count. A match in an earlier
    # parameter set is still a committed change even if the last one misses.
    returning = "RETURNING" in _outer_tokens(sql)
    changed = 0
    for params in args:
        if nested:
            cursor, inner = _run_nested(conn, sql, params)
        else:
            cursor, inner = conn.execute(sql, params), False
        if kind == "READ":
            changed += int(inner)
        else:
            count = len(cursor.fetchall()) if returning else cursor.fetchone()[0]
            changed += max(count, int(inner))
    return changed


class PublicationState:
    def __init__(self, lock):
        self._lock = lock
        self.generation = 0
        self.changes = Counter()
        self.pending = None
        self.targets = {}
        self._has_sequences = None
        self._sequence_ddl = False

    def _advance(self, changes):
        if changes:
            self.changes.update(changes)
            self.generation += 1

    def record(self, effects, count=1):
        changes = Counter()
        for effect in effects:
            if effect == "begin":
                # Explicit BEGIN must also exclude a second thread between client calls.
                self._lock.acquire()
                self.pending = Counter()
            elif effect in ("rollback", "commit"):
                if self._sequence_ddl:
                    self._has_sequences = None
                    self._sequence_ddl = False
                if effect == "commit" and self.pending:
                    changes.update(self.pending)
                if self.pending is not None:
                    self.pending = None
                    self._lock.release()
            elif effect:
                target = changes if self.pending is None else self.pending
                target[effect] += count
        self._advance(changes)

    def run(self, conn, sql, args=None, *, many=False):
        plan = _plan(sql)
        if not plan:
            return conn.execute(sql, args)
        opened_here = False
        try:
            for index, (query, effect) in enumerate(plan):
                last = index == len(plan) - 1
                result = self._one(conn, query, effect, args if last else None, many and last)
                if effect in ("begin", "commit", "rollback"):
                    opened_here = effect == "begin"
            return result
        except BaseException:
            if opened_here and self.pending is not None:
                # Earlier autocommits are already recorded. Roll back only the open suffix.
                self._one(conn, "ROLLBACK", "rollback", None, False)
            raise

    def _one(self, conn, sql, effect, args, many):
        if effect in ("begin", "commit", "rollback"):
            return self._execute(conn, sql, effect, args, many, None)
        # One discovery per catalog. Ordinary OLAP reads and inserts on the
        # sequence-free business schema need no additional metadata queries.
        before = _sequences(conn) if self._has_sequences is not False else None
        if before is not None:
            self._has_sequences = bool(before)
        if effect.startswith("other:") and "SEQUENCE" in _tokens(sql):
            self._has_sequences = None
            self._sequence_ddl = self.pending is not None
        return self._execute(conn, sql, effect, args, many, before)

    def _execute(self, conn, sql, effect, args, many, before):
        kind = effect.partition(":")[2].upper()
        count = len(args) if many else 1
        nested = effect.startswith("<cte>:")
        inner_changed = False
        try:
            if many and (nested or _needs_counts(kind, sql)):
                count = _matched(conn, sql, args, kind, nested)
                result = None
            elif nested:
                result, inner_changed = _run_nested(conn, sql, args)
            else:
                result = conn.executemany(sql, args) if many else conn.execute(sql, args)
        except BaseException:
            if effect in ("commit", "rollback"):
                self.record(["rollback", "uncertain:transaction"])
            elif self.pending is not None:
                # COMMIT on an aborted DuckDB transaction succeeds as a rollback.
                # A client-side parameter error, however, may leave a valid transaction.
                try:
                    conn.execute("SELECT 1")
                except duckdb.TransactionException as exc:
                    if "aborted" in str(exc).lower():
                        self.pending.clear()
                except duckdb.Error:
                    self.record(["uncertain:transaction"])
                else:
                    if many or nested or effect == "dynamic":
                        self.record(["uncertain:statement"])
            elif many or nested or effect == "dynamic":
                self.record(["uncertain:batch" if many else "uncertain:dynamic"])
            raise
        try:
            sequence_changed = False
            if before:
                if not many and not isinstance(result, _Buffered):
                    result = _Buffered(result)
                sequence_changed = before != _sequences(conn)
            if not many and kind in _DML:
                returning = "RETURNING" in _outer_tokens(sql)
                result = _Prefetched(result)
                if returning:
                    count = int(result.first is not None)
                elif result.first and isinstance(result.first[0], int):
                    count = result.first[0]
            if nested and not many:
                count = max(int(inner_changed), count if kind in _DML else 0)
            if sequence_changed and (not effect or not count):
                effect, count = "sequence:advance", 1
            if count:
                self.record([effect], count)
        except BaseException:
            self.record(["uncertain:result"])
            raise
        return result


class PublicationTracking:
    @contextmanager
    def oltp_transaction(self):
        with self._lock:
            run = self._publication.run
            run(self._conn, "BEGIN TRANSACTION")
            try:
                yield self
                run(self._conn, "COMMIT")
            except BaseException:
                if self._publication.pending is not None:
                    run(self._conn, "ROLLBACK")
                raise
            finally:
                self._write_gen += 1

    @property
    def publish_generation(self):
        with self._lock:
            return self._publication.generation

    @property
    def publish_changes(self):
        with self._lock:
            return self._publication.changes.copy()

    def _query(self, conn, sql, params):
        args = list(params) if params is not None else None
        if self.read_only:
            return conn.execute(sql, args)
        return self._publication.run(conn, sql, args)
