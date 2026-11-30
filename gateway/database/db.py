"""Thread-safe SQLite store.

Writes are queued and executed by a background writer thread so the UART
thread never waits on disk I/O. Reads use the same connection under a lock
(WAL mode keeps them short).
"""
import json
import queue
import sqlite3
import threading
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS telemetry_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    device_id TEXT NOT NULL,
    timestamp TEXT NOT NULL,
    temperature REAL,
    humidity REAL,
    fan INTEGER,
    pump INTEGER,
    lamp INTEGER,
    sensor_error TEXT
);
CREATE INDEX IF NOT EXISTS idx_telemetry_dev_ts ON telemetry_history(device_id, id DESC);

CREATE TABLE IF NOT EXISTS device_states (
    device_id TEXT PRIMARY KEY,
    online INTEGER NOT NULL DEFAULT 0,
    fan INTEGER,
    pump INTEGER,
    lamp INTEGER,
    temperature REAL,
    humidity REAL,
    last_seen TEXT
);

CREATE TABLE IF NOT EXISTS event_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp TEXT NOT NULL,
    device_id TEXT,
    level TEXT NOT NULL,
    category TEXT NOT NULL,
    message TEXT NOT NULL,
    metadata_json TEXT
);
CREATE INDEX IF NOT EXISTS idx_events_cat ON event_logs(category, id DESC);
"""

_STOP = object()


def _b(value):
    return None if value is None else int(bool(value))


class Database:
    def __init__(self, path, telemetry_max_rows=100000):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.telemetry_max_rows = telemetry_max_rows
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(str(self.path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA synchronous=NORMAL")
            self._conn.executescript(SCHEMA)
            self._conn.commit()
        self._queue = queue.Queue()
        self._inserts = 0
        self._writer = threading.Thread(target=self._write_loop, name="db-writer", daemon=True)
        self._writer.start()

    # ---------------------------------------------------------------- writer
    def _write_loop(self):
        while True:
            batch = [self._queue.get()]
            while len(batch) < 200:
                try:
                    batch.append(self._queue.get_nowait())
                except queue.Empty:
                    break
            stop = any(item is _STOP for item in batch)
            with self._lock:
                try:
                    for entry in batch:
                        if entry is _STOP:
                            continue
                        sql, params = entry
                        self._conn.execute(sql, params)
                    self._conn.commit()
                except sqlite3.Error as error:  # never kill the writer
                    print(f"[db] write failed: {error}")
                    try:
                        self._conn.rollback()
                    except sqlite3.Error:
                        pass
            if stop:
                return

    def _enqueue(self, sql, params):
        self._queue.put((sql, params))

    def close(self):
        self._queue.put(_STOP)
        self._writer.join(timeout=5)
        with self._lock:
            self._conn.close()

    # ---------------------------------------------------------------- writes
    def insert_telemetry(self, device_id, timestamp, temperature, humidity,
                         fan, pump, lamp, sensor_error):
        self._enqueue(
            "INSERT INTO telemetry_history(device_id,timestamp,temperature,humidity,fan,pump,lamp,sensor_error)"
            " VALUES(?,?,?,?,?,?,?,?)",
            (device_id, timestamp, temperature, humidity, _b(fan), _b(pump), _b(lamp), sensor_error))
        self._inserts += 1
        if self._inserts % 1000 == 0:
            self._enqueue(
                "DELETE FROM telemetry_history WHERE id <= (SELECT MAX(id) FROM telemetry_history) - ?",
                (self.telemetry_max_rows,))

    def upsert_device_state(self, device_id, online, actuators, temperature, humidity, last_seen):
        self._enqueue(
            "INSERT INTO device_states(device_id,online,fan,pump,lamp,temperature,humidity,last_seen)"
            " VALUES(?,?,?,?,?,?,?,?)"
            " ON CONFLICT(device_id) DO UPDATE SET online=excluded.online, fan=excluded.fan,"
            " pump=excluded.pump, lamp=excluded.lamp, temperature=excluded.temperature,"
            " humidity=excluded.humidity, last_seen=excluded.last_seen",
            (device_id, _b(online), _b(actuators.get("fan")), _b(actuators.get("pump")),
             _b(actuators.get("lamp")), temperature, humidity, last_seen))

    def insert_event(self, timestamp, device_id, level, category, message, metadata=None):
        meta = json.dumps(metadata, ensure_ascii=False, default=str) if metadata else None
        self._enqueue(
            "INSERT INTO event_logs(timestamp,device_id,level,category,message,metadata_json)"
            " VALUES(?,?,?,?,?,?)",
            (timestamp, device_id, level, category, message, meta))

    # ----------------------------------------------------------------- reads
    def _query(self, sql, params=()):
        with self._lock:
            return [dict(row) for row in self._conn.execute(sql, params).fetchall()]

    def get_telemetry(self, device_id, limit=50):
        rows = self._query(
            "SELECT * FROM telemetry_history WHERE device_id=? ORDER BY id DESC LIMIT ?",
            (device_id, limit))
        rows.reverse()  # oldest -> newest, handy for charts
        for row in rows:
            for key in ("fan", "pump", "lamp"):
                if row[key] is not None:
                    row[key] = bool(row[key])
        return rows

    def get_events(self, limit=50, category=None, device_id=None):
        sql, params, where = "SELECT * FROM event_logs", [], []
        if category:
            where.append("category=?")
            params.append(category)
        if device_id:
            where.append("(device_id=? OR device_id IS NULL)")
            params.append(device_id)
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY id DESC LIMIT ?"
        params.append(limit)
        rows = self._query(sql, tuple(params))
        for row in rows:
            raw = row.pop("metadata_json")
            row["metadata"] = json.loads(raw) if raw else None
        return rows

    def get_device_state(self, device_id):
        rows = self._query("SELECT * FROM device_states WHERE device_id=?", (device_id,))
        return rows[0] if rows else None
