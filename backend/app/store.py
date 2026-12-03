"""Durable module records; a write transaction holds its snapshot through validation.

模块数据仍保存在 `modules` 表；审定材料、回执和迁移状态属于流程内部资料，
单独放在 `documents` 表里，不参与 18 个业务模块的统计和 CSV 导出。
"""

from contextlib import closing, contextmanager
from contextvars import ContextVar
import json
import os
from pathlib import Path
import sqlite3

from app.seed import SEED_ROWS

# 审定材料流程的初始文档：迁移状态、材料、送审、回执。
DEFAULT_DOCUMENTS: dict[str, dict] = {
    "audit": {
        "migration": {"status": "运行中", "epoch": 1, "updated_at": ""},
        "materials": [],
        "submissions": [],
        "receipts": [],
    }
}


class Store:
    def __init__(self):
        self.path = Path(os.environ.get("WORKBENCH_DB", "runtime/workbench.sqlite3"))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.active = ContextVar("workbench_transaction", default=None)
        with closing(self.connect()) as db, db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS modules (name TEXT PRIMARY KEY, records TEXT NOT NULL)"
            )
            db.execute(
                "CREATE TABLE IF NOT EXISTS documents (name TEXT PRIMARY KEY, payload TEXT NOT NULL)"
            )
            db.executemany(
                "INSERT OR IGNORE INTO modules VALUES (?,?)",
                [
                    (name, json.dumps(rows, ensure_ascii=False))
                    for name, rows in SEED_ROWS.items()
                ],
            )
            db.executemany(
                "INSERT OR IGNORE INTO documents VALUES (?,?)",
                [
                    (name, json.dumps(payload, ensure_ascii=False))
                    for name, payload in DEFAULT_DOCUMENTS.items()
                ],
            )

    def connect(self):
        return sqlite3.connect(self.path, timeout=10)

    @staticmethod
    def read(db, module):
        row = db.execute(
            "SELECT records FROM modules WHERE name=?", (module,)
        ).fetchone()
        return json.loads(row[0]) if row else []

    @staticmethod
    def read_doc(db, name):
        row = db.execute(
            "SELECT payload FROM documents WHERE name=?", (name,)
        ).fetchone()
        return json.loads(row[0]) if row else None

    @contextmanager
    def transaction(self, modules=(), docs=()):
        """在一个写事务里原子地读写多个模块与流程文档。"""
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            data = {
                ("module", name): self.read(db, name) for name in modules
            }
            data.update({
                ("doc", name): self.read_doc(db, name) for name in docs
            })
            token = self.active.set((db, data))
            try:
                yield data
                for (kind, name), payload in data.items():
                    if payload is None:
                        continue
                    if kind == "module":
                        db.execute(
                            "UPDATE modules SET records=? WHERE name=?",
                            (json.dumps(payload, ensure_ascii=False), name),
                        )
                    else:
                        db.execute(
                            "INSERT INTO documents(name, payload) VALUES(?,?) "
                            "ON CONFLICT(name) DO UPDATE SET payload=excluded.payload",
                            (name, json.dumps(payload, ensure_ascii=False)),
                        )
            finally:
                self.active.reset(token)

    @contextmanager
    def edit(self, module):
        with self.transaction(modules=(module,)):
            yield

    def module_names(self):
        return sorted(SEED_ROWS)

    def rows(self, module):
        active = self.active.get()
        if active:
            db, data = active
            key = ("module", module)
            if key in data:
                return data[key]
            return self.read(db, module)
        with closing(self.connect()) as db:
            return self.read(db, module)

    def doc(self, name):
        active = self.active.get()
        if active:
            db, data = active
            key = ("doc", name)
            if key in data:
                return data[key]
            return self.read_doc(db, name)
        with closing(self.connect()) as db:
            return self.read_doc(db, name)

    def find(self, module, entry_id):
        return next((row for row in self.rows(module) if row["id"] == entry_id), None)

    def overview(self):
        with closing(self.connect()) as db:
            modules = []
            for key, encoded in db.execute(
                "SELECT name, records FROM modules ORDER BY name"
            ):
                rows = json.loads(encoded)
                modules.append(
                    dict(
                        name=key,
                        created=len(rows),
                        pending=sum(bool(r.get("pending")) for r in rows),
                        abnormal=sum(bool(r.get("abnormal")) for r in rows),
                    )
                )
        cards = [{"label": "业务模块", "value": len(modules)}]
        for field, label in [
            ("created", "记录总数"),
            ("pending", "待处理"),
            ("abnormal", "异常量"),
        ]:
            cards.append({"label": label, "value": sum(row[field] for row in modules)})
        return {"cards": cards, "modules": modules}


store = Store()
