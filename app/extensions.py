import queue
import time
import pymysql
from pymysql.constants import CLIENT
from flask import current_app


class _ConnectionPool:
    def __init__(self, max_size=8, autocommit=False, multi_statements=False):
        self._pool = queue.LifoQueue(maxsize=max_size)
        self._autocommit = autocommit
        self._multi_statements = multi_statements
        self._idle_ping_seconds = 35.0

    def _create_raw(self, cfg):
        kwargs = {
            "host": cfg["MYSQL_HOST"],
            "port": cfg["MYSQL_PORT"],
            "user": cfg["MYSQL_USER"],
            "password": cfg["MYSQL_PASSWORD"],
            "database": cfg["MYSQL_DB"],
            "charset": "utf8mb4",
            "cursorclass": pymysql.cursors.DictCursor,
            "autocommit": self._autocommit,
            "connect_timeout": 10,
            "read_timeout": 20,
            "write_timeout": 20,
        }
        if self._multi_statements:
            kwargs["client_flag"] = CLIENT.MULTI_STATEMENTS
        return pymysql.connect(**kwargs)

    def acquire(self, cfg):
        now = time.monotonic()
        while True:
            try:
                raw, last_used = self._pool.get_nowait()
            except queue.Empty:
                return self._create_raw(cfg)

            if not raw.open:
                continue

            if now - last_used > self._idle_ping_seconds:
                try:
                    raw.ping(reconnect=True)
                except Exception:
                    try:
                        raw.close()
                    except Exception:
                        pass
                    continue
            return raw

    def release(self, raw):
        if raw is None or not raw.open:
            return
        try:
            self._pool.put_nowait((raw, time.monotonic()))
        except queue.Full:
            try:
                raw.close()
            except Exception:
                pass


class PooledConnection:
    """Drop-in PyMySQL connection wrapper that returns connections to the pool on close()."""

    def __init__(self, pool, raw):
        self._pool = pool
        self._raw = raw
        self._closed = False
        self._needs_rollback = False

    def cursor(self, *args, **kwargs):
        self._needs_rollback = True
        return self._raw.cursor(*args, **kwargs)

    def commit(self):
        self._raw.commit()
        self._needs_rollback = False

    def rollback(self):
        self._raw.rollback()
        self._needs_rollback = False

    def close(self):
        if self._closed:
            return
        self._closed = True
        raw = self._raw
        self._raw = None
        if raw is None or not raw.open:
            return
        if self._needs_rollback:
            try:
                raw.rollback()
            except Exception:
                try:
                    raw.close()
                except Exception:
                    pass
                return
        self._pool.release(raw)

    def __getattr__(self, name):
        return getattr(self._raw, name)


_rw_pool = _ConnectionPool(max_size=8, autocommit=False, multi_statements=False)
_ro_multi_pool = _ConnectionPool(max_size=8, autocommit=True, multi_statements=True)


def get_db_connection():
    cfg = current_app.config
    raw = _rw_pool.acquire(cfg)
    return PooledConnection(_rw_pool, raw)


def fetch_one_ro(sql, params=()):
    """Fast read-only single-row lookup using pooled autocommit connection (zero rollback RTT)."""
    cfg = current_app.config
    for attempt in range(2):
        raw = _ro_multi_pool.acquire(cfg)
        try:
            with raw.cursor() as cur:
                cur.execute(sql, params)
                row = cur.fetchone()
            _ro_multi_pool.release(raw)
            return row
        except pymysql.OperationalError:
            try:
                raw.close()
            except Exception:
                pass
            if attempt == 1:
                raise


def fetch_dashboard_queries(queries):
    """Execute multiple parameterless SELECT statements in a single network round-trip."""
    cfg = current_app.config
    combined_sql = ";\n".join(q.strip().rstrip(";") for q in queries) + ";"
    for attempt in range(2):
        raw = _ro_multi_pool.acquire(cfg)
        try:
            results = []
            with raw.cursor() as cur:
                cur.execute(combined_sql)
                results.append(cur.fetchall())
                while cur.nextset():
                    results.append(cur.fetchall())
            _ro_multi_pool.release(raw)
            return results[:len(queries)]
        except pymysql.OperationalError:
            try:
                raw.close()
            except Exception:
                pass
            if attempt == 1:
                raise
