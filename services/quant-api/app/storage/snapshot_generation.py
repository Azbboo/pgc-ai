"""Committed OLAP changes, independent of query-cache invalidation. Caller owns the writer lock."""

from __future__ import annotations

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
            yield ""


def _nested_write(tokens):
    # An outer Count (even zero) says nothing about side effects of a CTE.
    depth = 0
    for i, word in enumerate(tokens):
        if word == "(":
            depth += 1
        elif word == ")":
            depth -= 1
        elif depth and word in {"INSERT", "UPDATE", "DELETE", "MERGE"} and tokens[i-1] != "AS":
            return True
    return False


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
    if _nested_write(tokens):
        return "nested:write"
    if kind in {"SET", "VARIABLE_SET", "PRAGMA", "SHOW", "RESET"}:
        return ""
    if kind == "CALL" and tuple(t for t in tokens if t) in {("CHECKPOINT",), ("FORCE", "CHECKPOINT")}:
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


class PublicationState:
    def __init__(self, lock):
        self._lock = lock
        self.generation = 0
        self.changes = Counter()
        self.pending = None
        self.targets = {}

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
        try:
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
                    if many or effect == "dynamic":
                        self.record(["uncertain:statement"])
            elif many or effect in ("dynamic", "nested:write"):
                self.record(["uncertain:batch" if many else "uncertain:dynamic"])
            raise
        if not many and effect.partition(":")[2].upper() in _DML:
            try:
                returning = "RETURNING" in _tokens(sql)
                result = _Prefetched(result)
                if result.first is None and returning:
                    return result
                if not returning and result.first and isinstance(result.first[0], int):
                    if result.first[0] > 0:
                        self.record([effect], result.first[0])
                    return result
            except BaseException:
                self.record(["uncertain:result"])
                raise
        self.record([effect], len(args) if many else 1)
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
