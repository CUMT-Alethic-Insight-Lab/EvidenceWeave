"""Local append-only review records for a frozen EvidenceWeave project."""

import hashlib
import json
import os
import re
import sqlite3
import tempfile
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path


ROLES = {"一作", "二作", "协作建议"}
FIELDS = {
    "s": set(
        "expression opinion decision zh en enRequest origin target suggestion flag "
        "customSource limitNote risk comparison compareNote".split()
    ),
    "e": set("direction strength read reason pin counter suggestion quote translation model translationNote".split()),
    "p": set("logic zh en suggestion placement".split()),
}
CHOICES = {
    "expression": ("表达清楚", "需澄清", "存在歧义", "与本意不符", "待讨论"),
    "decision": ("保留", "修改", "拆分", "合并", "移位", "暂缓", "不采用", "补入"),
    "read": ("已对原文核对", "对照原文及译文", "仅读辅助译文", "尚未取得原文", "需要再查"),
    "flag": ("待讨论", "已处理"),
    "direction": ("支持", "反向", "混合", "不可比", "未决", "不适用"),
    "strength": ("强", "中", "弱", "无直接证据", "未决", "不适用"),
    "risk": ("核心", "局部", "背景", "不适用"),
    "comparison": ("对应", "部分对应", "不对应", "待核"),
}
MARK_FIELD = re.compile(r"mark_[a-z0-9]{12,40}")
INVALID_TEXT = re.compile(r"[\x00\ud800-\udfff]")
RECORD_COLUMNS = "rev, role, scope, field, value, stamp, origin, prior"


class Invalid(ValueError):
    """The review packet, field, or query does not match the project."""


def require(condition, reason):
    if not condition:
        raise Invalid(reason)


def timestamp():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def valid_text(value):
    return isinstance(value, str) and not INVALID_TEXT.search(value)


class Records:
    def __init__(self, project, state: Path | None = None):
        self.dataset = project.dataset
        self.ids = project.scopes
        self.items = {item["id"]: item for item in project.data["items"]}
        self.previous = {item["id"]: item for item in project.data["previousItems"]}
        self.folder = Path(project.state if state is None else state)
        self.folder.mkdir(parents=True, exist_ok=True)
        self.db = self.folder / "evidenceweave.sqlite3"
        require(not self.db.is_symlink(), "审阅数据库须是本地普通文件")
        with closing(self.conn()) as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS revisions (
                    rev INTEGER PRIMARY KEY AUTOINCREMENT,
                    dataset TEXT NOT NULL, role TEXT NOT NULL, scope TEXT NOT NULL,
                    field TEXT NOT NULL, value TEXT NOT NULL, stamp TEXT NOT NULL,
                    origin TEXT NOT NULL, prior INTEGER NOT NULL
                );
                CREATE INDEX IF NOT EXISTS by_item ON revisions(dataset, role, scope, field, rev);
                """
            )

    def conn(self):
        conn = sqlite3.connect(self.db, timeout=8, isolation_level=None)
        try:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA synchronous=FULL")
        except BaseException:
            conn.close()
            raise
        return conn

    def _valid_scope(self, scope):
        return (
            isinstance(scope, str)
            and len(scope) > 2
            and scope[1] == ":"
            and scope[0] in FIELDS
            and scope[2:] in self.ids.get(scope[0], ())
        )

    def _validate_mark(self, item_id, value):
        try:
            mark = json.loads(value)
        except (ValueError, RecursionError) as exc:
            raise Invalid("无效划注") from exc
        require(isinstance(mark, dict), "无效划注")
        lane, start, text, note = (mark.get(key) for key in ("lane", "start", "text", "note"))
        require(
            lane in ("en", "zh", "old") and type(start) is int and start >= 0
            and valid_text(text) and bool(text) and valid_text(note),
            "无效划注",
        )
        item = self.items[item_id]
        if lane == "old":
            old = self.previous.get(item.get("oldId"), {})
            original = old.get("en") or old.get("zh", "")
        else:
            original = item.get(lane, "")
        # DOM selection offsets and String.length count UTF-16 code units.
        selected = text.encode("utf-16-le")
        require(len(selected) <= 20_000, "划注文字过长")
        offset = start * 2
        require(original.encode("utf-16-le")[offset:offset + len(selected)] == selected,
                "划注未匹配当前底稿")

    def validate(self, row):
        require(isinstance(row, dict), "记录格式错误")
        role, scope, field, value, prior = (
            row.get(key) for key in ("role", "scope", "field", "value", "prior")
        )
        require(isinstance(role, str) and role in ROLES, "未知记录人")
        require(self._valid_scope(scope), "未识别的原稿位置")
        is_mark = isinstance(field, str) and scope[0] == "s" and MARK_FIELD.fullmatch(field)
        require(isinstance(field, str) and (field in FIELDS[scope[0]] or is_mark), "未知记录类型")
        require((role == "协作建议") == (field == "suggestion"), "作者原文与协作建议必须分别保存")
        require(valid_text(value) and len(value) <= 65_000, "内容超长或字符无效")
        require(type(prior) is int and 0 <= prior < 2 ** 63, "版本错误")
        if value and field in CHOICES:
            require(value in CHOICES[field], "未知选项")
        if value and is_mark:
            self._validate_mark(scope[2:], value)
        return role, scope, field, value, prior

    def query(self, after=0, scope=None, all_events=False):
        require(type(after) is int and 0 <= after < 2 ** 63, "版本错误")
        sql = f"SELECT {RECORD_COLUMNS} FROM revisions WHERE dataset=? AND rev>?"
        args = [self.dataset, after]
        if scope not in (None, ""):
            require(self._valid_scope(scope), "未识别的原稿位置")
            sql += " AND scope=?"
            args.append(scope)
        if not all_events:
            sql += " AND rev IN (SELECT max(rev) FROM revisions WHERE dataset=? GROUP BY role, scope, field)"
            args.append(self.dataset)
        with closing(self.conn()) as conn:
            records = [dict(row) for row in conn.execute(sql + " ORDER BY rev", args)]
        return {"dataset": self.dataset, "records": records, "cursor": records[-1]["rev"] if records else after}

    def write(self, packet):
        require(isinstance(packet, dict) and packet.get("dataset") == self.dataset, "资料版本不一致，不能覆盖")
        rows = packet.get("records")
        require(isinstance(rows, list) and 1 <= len(rows) <= 20_000, "写入条数异常")
        values = [self.validate(row) for row in rows]
        require(len({row[:3] for row in values}) == len(values), "同一批次重复字段")

        importing = packet.get("source") == "import"
        origin = "导入" if importing else "本机"
        saved, conflicts = [], []
        with closing(self.conn()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            stamp = timestamp()
            for role, scope, field, value, prior in values:
                key = (self.dataset, role, scope, field)
                current = conn.execute(
                    f"SELECT {RECORD_COLUMNS} FROM revisions WHERE dataset=? AND role=? AND scope=? AND field=?"
                    " ORDER BY rev DESC LIMIT 1", key,
                ).fetchone()
                if current is not None:
                    if current["value"] == value:
                        saved.append(dict(current))
                        continue
                    if importing or current["rev"] != prior:
                        conflicts.append(dict(current))
                        continue
                elif prior != 0:
                    conflicts.append(dict(rev=0, role=role, scope=scope, field=field, value="",
                                          stamp="", origin="", prior=0))
                    continue

                entry = conn.execute(
                    "INSERT INTO revisions(dataset, role, scope, field, value, stamp, origin, prior) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (*key, value, stamp, origin, prior),
                )
                saved.append(dict(rev=entry.lastrowid, role=role, scope=scope, field=field, value=value,
                                  stamp=stamp, origin=origin, prior=prior))
        return {"dataset": self.dataset, "records": saved, "conflicts": conflicts}

    def backup(self):
        """Save a complete JSON history for this dataset in the state directory."""
        snapshot = {"schema": "ew-events-v1", **self.query(all_events=True)}
        data = (json.dumps(snapshot, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-%f")
        digest = hashlib.sha256(data).hexdigest()[:10]
        path = self.folder / f"changes-{stamp}-{digest}.json"
        # Publish only after the complete snapshot has been flushed in the same filesystem.
        with tempfile.TemporaryDirectory(prefix=".snapshot-", dir=self.folder) as temp:
            temp_path = Path(temp) / path.name
            with temp_path.open("wb") as file:
                file.write(data)
                file.flush()
                os.fsync(file.fileno())
            temp_path.replace(path)
        return path
