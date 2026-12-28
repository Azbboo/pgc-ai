"""Committed OLAP changes, independent of query-cache invalidation. Caller owns the writer lock."""

from __future__ import annotations

import re
from collections import Counter
from contextlib import contextmanager
from functools import lru_cache

import duckdb

_DML = {"INSERT", "UPDATE", "DELETE", "MERGE_INTO", "COPY"}
_TARGET = re.compile(r'\b(?:into|update|delete\s+from|copy)\s+([\w."]+)', re.I)
_SIDE_EFFECT = re.compile(r"\b(?:nextval|query|query_table|setval)\b", re.I)


def _tokens(sql):
    # DuckDB reports UTF-8 byte offsets. Quoted literals, identifiers and comments
    # must not turn a COPY FROM into an export or a ROLLBACK into a COMMIT.
    raw = sql.encode()
    for pos, kind in duckdb.tokenize(sql):
        if kind.name in {"keyword", "identifier", "operator"}:
            match = re.match(rb"[\w]+|[()]", raw[pos:])
            if match:
                yield match[0].decode().upper()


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
    if _SIDE_EFFECT.search(sql):
        return "dynamic"
    if kind in {"SET", "VARIABLE_SET", "PRAGMA", "SHOW", "RESET"}:
        return ""
    if kind == "CALL" and tuple(_tokens(sql)) in {("CHECKPOINT",), ("FORCE", "CHECKPOINT")}:
        return ""
    if kind == "EXPLAIN" and "ANALYZE" not in _tokens(sql):
        return ""
    if kind == "SELECT" or (kind == "COPY" and _export(sql)):
        return ""
    if kind in _DML:
        match = _TARGET.search(sql)
        table = match[1].strip('"').lower() if match else "unknown"
        return f"{table}:{kind.lower()}"
    return "other:" + kind.lower()


@lru_cache(maxsize=512)
def _effects(sql):
    # Parse only. No connection to a database file and no execution of application SQL.
    return tuple(_effect(s) for s in duckdb.extract_statements(sql))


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
        effects = _effects(sql)
        try:
            result = conn.executemany(sql, args) if many else conn.execute(sql, args)
        except BaseException:
            if len(effects) > 1 and any(effects):
                if set(effects).intersection({"begin", "commit", "rollback"}):
                    # A failed script may already have committed one part and left another open.
                    try:
                        conn.execute("ROLLBACK")
                    except duckdb.Error:
                        pass
                    self.record(["rollback"])
                self.record(["uncertain:multiple"])
            elif effects in (("commit",), ("rollback",)):
                self.record(["rollback", "uncertain:transaction"])
            elif many or effects == ("dynamic",):
                self.record(["uncertain:batch" if many else "uncertain:dynamic"])
            raise
        if not many and len(effects) == 1 and effects[0].partition(":")[2].upper() in _DML:
            try:
                returning = "RETURNING" in _tokens(sql)
                result = _Prefetched(result)
                if result.first is None and returning:
                    return result
                if not returning and result.first and isinstance(result.first[0], int):
                    if result.first[0] > 0:
                        self.record(effects, result.first[0])
                    return result
            except BaseException:
                self.record(["uncertain:result"])
                raise
        self.record(effects, len(args) if many else 1)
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
