"""Optional Chromium regression. Only the bundled demo and temporary SQLite files are used."""
from contextlib import contextmanager
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import unittest

from playwright.sync_api import sync_playwright

from desk import Desk, ROOT
from ew_project import Project


class TrialDesk(Desk):
    # Rebind the exact same loopback address during the test, including on Unix.
    allow_reuse_address = True


@contextmanager
def serve(project, state, port=0):
    with TrialDesk(project, state, port) as server:
        worker = Thread(target=server.serve_forever, kwargs={'poll_interval': .01}, daemon=True)
        worker.start()
        try:
            yield server
        finally:
            server.shutdown()
            worker.join()


class WorkspaceTest(unittest.TestCase):
    def test_switch_recover_and_restart(self):
        with TemporaryDirectory() as folder, sync_playwright() as pw:
            browser = pw.chromium.launch()
            context = browser.new_context(viewport={'width': 1500, 'height': 940})
            context.set_default_timeout(5000)
            project = Project(ROOT / 'examples' / 'paper.json')
            a, b = Path(folder) / 'A', Path(folder) / 'B'

            def open_page():
                page = context.new_page()
                page.goto(origin)
                page.wait_for_selector('#save[data-state=ok]')
                return page

            opinion = 'textarea[data-field=opinion][data-scope="s:S1"]'
            with serve(project, a) as server:
                origin, port = server.origin, server.server_port
                old = open_page()
                # An older browser queue has no trustworthy workspace binding.
                old.evaluate("""dataset => localStorage.setItem('ew-review:' + dataset + ':queue-old',
                    JSON.stringify([{role:'一作', scope:'s:S1', field:'en', value:'legacy', prior:0}]))""",
                             project.dataset)

            old.fill(opinion, 'draft-A')
            with serve(project, b, port) as server:
                old.keyboard.press('Control+s')
                old.wait_for_selector('#save[title*="已停止同步"]')
                old.wait_for_selector('dialog[open]')
                old.keyboard.press('Escape')
                old.click('#io')
                with old.expect_download() as download:
                    old.click('[data-ej-action=bundle]')
                pack = json.loads(download.value.path().read_text(encoding='utf-8'))
                self.assertEqual([r['value'] for r in pack['pending']], ['draft-A'])
                self.assertFalse(pack['historyAvailable'])
                self.assertEqual(pack['records'], [])
                # A successful but mismatched first read must not replace the
                # identity supplied by /api/project or populate the editor.
                for field in ('dataset', 'workspace'):
                    mixed = context.new_page()

                    def wrong_identity(route):
                        data = route.fetch().json()
                        data[field] = 'different'
                        data['records'] = [dict(role='一作', scope='s:S1', field='opinion',
                                                value='foreign', rev=1)]
                        route.fulfill(json=data)

                    mixed.route('**/api/records?*', wrong_identity)
                    mixed.goto(origin)
                    mixed.wait_for_selector('#save[title*="已停止同步"]')
                    self.assertEqual(mixed.input_value(opinion), '')
                    mixed.close()
                other = open_page()
                self.assertEqual(other.input_value(opinion), '')
                other.click('#save')
                other.wait_for_selector('[data-ej-action=retry]')
                self.assertEqual(other.locator('[data-ej-action=recovery]').count(), 0)
                other.close()
                self.assertEqual(server.store.query(all_events=True)['records'], [])
                self.assertEqual(list(b.glob('changes-*.json')), [])

            with serve(project, a, port) as server:
                back = open_page()
                back.click('#save')
                back.click('[data-ej-action=recovery]')
                self.assertEqual(back.locator('[data-ej-action=recover]').count(), 1)
                back.click('[data-ej-action=recover]')
                back.wait_for_selector('#save[data-state=ok]')
                self.assertEqual([r['value'] for r in server.store.query()['records']], ['draft-A'])
                back.close()
                resumed = open_page()

            with serve(project, a, port) as server:
                resumed.fill(opinion, 'after-restart')
                resumed.keyboard.press('Control+s')
                resumed.wait_for_selector('#save[data-state=ok]')
                self.assertEqual([r['value'] for r in server.store.query(all_events=True)['records']],
                                 ['draft-A', 'after-restart'])
            browser.close()


if __name__ == '__main__':
    unittest.main()
