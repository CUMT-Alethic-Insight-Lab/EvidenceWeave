"""Tests for the standalone record store using synthetic data and temporary state."""

import json
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

from ew_records import Invalid, Records


def project(state, dataset="1" * 64):
    return SimpleNamespace(
        state=state,
        dataset=dataset,
        scopes={"s": {"cur", "other", "added"}, "p": {"01.1"}, "e": {"cur.1"}},
        data={
            "items": [
                dict(id="cur", en="A🌱B", zh="当前句", oldId="was"),
                dict(id="other", en="New", zh="", oldId="zh-only"),
                dict(id="added", en="Added", zh="", oldId=""),
            ],
            "previousItems": [
                dict(id="was", en="🌱old", zh="旧句"),
                dict(id="zh-only", en="", zh="旧段"),
            ],
        },
    )


def edit(value, prior=0, *, role="一作", scope="s:cur", field="opinion"):
    return dict(role=role, scope=scope, field=field, value=value, prior=prior)


class RecordsTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.state = Path(temp.name)
        self.project = project(self.state)
        self.store = Records(self.project)

    def write(self, *rows, source="editor"):
        return self.store.write(dict(dataset=self.project.dataset, source=source, records=list(rows)))

    def test_append_query_and_retry(self):
        initial, = self.write(edit("改写一"))["records"]
        changed, = self.write(edit("改写二", initial["rev"]))["records"]
        self.assertEqual(self.write(edit("改写二", initial["rev"]))["records"], [changed])
        self.assertEqual(self.write(edit("过期意见", initial["rev"]))["conflicts"], [changed])
        self.assertEqual(self.store.query()["records"], [changed])
        self.assertEqual(self.store.query(after=initial["rev"])["records"], [changed])
        self.assertEqual(self.store.query(after=changed["rev"])["cursor"], changed["rev"])
        self.assertEqual(self.store.query(scope="s:other")["records"], [])
        self.assertEqual(self.store.query(scope="s:cur", all_events=True)["records"], [initial, changed])
        self.assertEqual(Records(self.project).query()["records"], [changed])

    def test_role_scope_and_dataset_are_part_of_identity(self):
        written = self.write(
            edit("作者一"), edit("作者二", role="二作"),
            edit("可调整论证", role="协作建议", field="suggestion"),
            edit("段落调整", scope="p:01.1", field="placement"),
            edit("强", scope="e:cur.1", field="strength"),
        )["records"]
        version2 = Records(project(self.state, "2" * 64))
        self.assertEqual(version2.query()["records"], [])
        with self.assertRaises(Invalid):
            version2.write(dict(dataset=self.project.dataset, records=[edit("异版")]))
        version2.write(dict(dataset=version2.dataset, records=[edit("新稿")]))
        self.assertEqual(self.store.query()["records"], written)
        self.assertEqual(self.store.query(scope="s:cur")["records"], written[:3])

    def test_clear_and_import_keep_the_version(self):
        initial, = self.write(edit("曾填写"))["records"]
        cleared, = self.write(edit("", initial["rev"]))["records"]
        self.assertEqual(self.write(edit(""))["records"], [cleared])
        for prior in (0, cleared["rev"]):
            self.assertEqual(self.write(edit("旧备份", prior), source="import")["conflicts"], [cleared])
        blank, = self.write(edit("", field="compareNote"))["records"]
        self.assertGreater(blank["rev"], cleared["rev"])
        self.assertEqual(self.write(edit("尝试填回", field="compareNote"), source="import")["conflicts"], [blank])
        added, = self.write(edit("", field="risk"), source="import")["records"]
        self.assertEqual(added["origin"], "导入")
        self.assertEqual(self.store.query()["records"], [cleared, blank, added])

    def test_invalid_batch_does_not_write_a_prefix(self):
        invalid_rows = [
            edit("作者值", role="协作建议"), edit("建议", field="suggestion"),
            edit("原字段", scope="e:cur.1", field="support"), edit("x", scope="q:cur"),
            edit("强", field="risk"), edit("候选", field="comparison"),
            edit("直接支持", scope="e:cur.1", field="direction"),
            edit("NUL\x00"), edit("\udfff"), edit("x", True), edit("x", 2 ** 63),
            {**edit("x"), "role": []}, {**edit("x"), "scope": 0},
            {**edit("x"), "field": {}},
        ]
        for row in invalid_rows:
            with self.subTest(row=row), self.assertRaises(Invalid):
                self.write(edit("可保存", scope="s:other"), row)
        with self.assertRaises(Invalid):
            self.write(edit("重复一"), edit("重复二"))
        for scope in ("e:cur", "x:cur", "s-cur", 0):
            with self.subTest(scope=scope), self.assertRaises(Invalid):
                self.store.query(scope=scope)
        self.assertEqual(self.store.query()["records"], [])

    def test_marks_check_utf16_offsets_and_predecessor(self):
        field = "mark_a0123456789z"

        def mark(lane, start, text, scope="s:cur", mark_field=field):
            value = json.dumps(dict(lane=lane, start=start, text=text, note="核对"))
            return edit(value, scope=scope, field=mark_field)

        current, = self.write(mark("en", 3, "B"))["records"]
        old, = self.write(mark("old", 2, "old", mark_field="mark_a0123456789x"))["records"]
        fallback, = self.write(mark("old", 0, "旧段", scope="s:other"))["records"]
        for row in (mark("en", 2, "B"), mark("old", 1, "old"), mark("old", 0, "旧句"),
                    mark("old", 0, "Added", scope="s:added"), mark("en", True, "A"),
                    mark("en", 1, "\ud83c")):
            with self.subTest(row=row), self.assertRaises(Invalid):
                self.write(row)
        cleared, = self.write(edit("", current["rev"], field=field))["records"]
        self.assertEqual(self.store.query(all_events=True)["records"], [current, old, fallback, cleared])

    def test_concurrent_edits_report_saved_version_to_loser(self):
        initial, = self.write(edit("初稿"))["records"]
        barrier = threading.Barrier(2, timeout=10)

        def write_after_barrier(value):
            worker = Records(self.project)
            barrier.wait()
            return worker.write(dict(dataset=worker.dataset, records=[edit(value, initial["rev"])]))

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(write_after_barrier, ["分支一", "分支二"]))
        winner, = [row for result in results for row in result["records"]]
        loser_saw, = [row for result in results for row in result["conflicts"]]
        self.assertEqual(loser_saw, winner)
        self.assertEqual(self.store.query(all_events=True)["records"], [initial, winner])

    def test_backup_contains_only_current_dataset_events(self):
        legacy_db = self.state / "review.sqlite3"
        legacy_db.write_bytes(b"unrelated existing file")
        override = self.state / "override"
        Records(self.project, state=override).write(dict(dataset=self.project.dataset, records=[edit("独立库")]))
        self.assertEqual(self.store.query()["records"], [])
        initial, = self.write(edit("意见"))["records"]
        self.write(edit("", initial["rev"]))
        different_version = Records(project(self.state, "3" * 64))
        different_version.write(dict(dataset=different_version.dataset, records=[edit("异版")]))
        saved = self.store.backup()
        self.assertEqual(saved.parent, self.state)
        self.assertEqual(
            json.loads(saved.read_text(encoding="utf-8")),
            {"schema": "ew-events-v1", **self.store.query(all_events=True)},
        )
        self.assertEqual(Records(self.project).query(), self.store.query())
        self.assertEqual(legacy_db.read_bytes(), b"unrelated existing file")


if __name__ == "__main__":
    unittest.main()
