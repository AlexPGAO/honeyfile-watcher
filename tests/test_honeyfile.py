"""Test suite for honeyfile-monitor. Runs under pytest or plain unittest:

    python -m unittest discover tests -v
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import time
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from honeyfile import alerts, config, dashboard, decoys  # noqa: E402
from honeyfile.events import Debouncer, HoneyEvent  # noqa: E402
from honeyfile.storage import EventStore, JsonlLogger  # noqa: E402

MINIMAL_TOML = """
[monitor]
cooldown_seconds = 5

[[honeyfiles]]
path = "{path}"
type = "xlsx"

[alerts.discord]
enabled = true
"""


class TestConfig(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        os.environ.pop(config.ENV_DISCORD_WEBHOOK, None)

    def tearDown(self):
        self.tmp.cleanup()
        os.environ.pop(config.ENV_DISCORD_WEBHOOK, None)

    def _write(self, text: str) -> Path:
        p = self.dir / "config.toml"
        p.write_text(text)
        return p

    def test_load_basic(self):
        hp = self.dir / "decoy.xlsx"
        cfg = config.load(self._write(MINIMAL_TOML.format(path=hp)))
        self.assertEqual(cfg.cooldown_seconds, 5.0)
        self.assertEqual(len(cfg.honeyfiles), 1)
        self.assertEqual(cfg.honeyfiles[0].path, hp)

    def test_env_var_overrides_webhook(self):
        os.environ[config.ENV_DISCORD_WEBHOOK] = "https://discord.com/api/webhooks/1/x"
        cfg = config.load(self._write(MINIMAL_TOML.format(path=self.dir / "d.xlsx")))
        self.assertTrue(cfg.discord.usable)

    def test_dotenv_loaded_from_config_dir(self):
        (self.dir / ".env").write_text(
            f'{config.ENV_DISCORD_WEBHOOK}="https://discord.com/api/webhooks/2/y"\n'
        )
        cfg = config.load(self._write(MINIMAL_TOML.format(path=self.dir / "d.xlsx")))
        self.assertEqual(cfg.discord.webhook_url, "https://discord.com/api/webhooks/2/y")

    def test_placeholder_webhook_not_usable(self):
        """Regression for the v1 'YOUER_' typo bug: unset/placeholder
        webhooks must be treated as unusable, never POSTed to."""
        cfg = config.load(self._write(MINIMAL_TOML.format(path=self.dir / "d.xlsx")))
        self.assertTrue(cfg.discord.enabled)
        self.assertFalse(cfg.discord.usable)
        ev = HoneyEvent(path="x", event_type="MODIFIED")
        self.assertFalse(alerts.send_discord(cfg.discord, ev))

    def test_missing_config_raises(self):
        with self.assertRaises(config.ConfigError):
            config.load(self.dir / "nope.toml")

    def test_no_honeyfiles_raises(self):
        p = self._write("[monitor]\ncooldown_seconds = 1\n")
        with self.assertRaises(config.ConfigError):
            config.load(p)

    def test_bad_type_raises(self):
        p = self._write('[[honeyfiles]]\npath = "/tmp/x"\ntype = "exe"\n')
        with self.assertRaises(config.ConfigError):
            config.load(p)


class TestDecoys(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_xlsx_is_real_zip_with_required_parts(self):
        """Regression for v1's CSV-text-named-.xlsx decoy."""
        p = self.dir / "cards.xlsx"
        decoys.make_xlsx(p)
        self.assertTrue(zipfile.is_zipfile(p))
        with zipfile.ZipFile(p) as z:
            names = set(z.namelist())
            self.assertIn("[Content_Types].xml", names)
            self.assertIn("xl/workbook.xml", names)
            self.assertIn("xl/worksheets/sheet1.xml", names)
            sheet = z.read("xl/worksheets/sheet1.xml").decode()
            self.assertIn("Cardholder Name", sheet)

    def test_docx_is_real_zip(self):
        p = self.dir / "passwords.docx"
        decoys.make_docx(p)
        self.assertTrue(zipfile.is_zipfile(p))
        with zipfile.ZipFile(p) as z:
            doc = z.read("word/document.xml").decode()
            self.assertIn("MASTER PASSWORD LIST", doc)

    def test_deploy_creates_missing_and_skips_existing(self):
        hfs = [
            config.Honeyfile(path=self.dir / "a.xlsx", type="xlsx"),
            config.Honeyfile(path=self.dir / "b.txt", type="txt"),
        ]
        (self.dir / "b.txt").write_text("already here")
        results = dict(decoys.deploy(hfs))
        self.assertEqual(results[self.dir / "a.xlsx"], "created")
        self.assertEqual(results[self.dir / "b.txt"], "exists")
        self.assertEqual((self.dir / "b.txt").read_text(), "already here")

    def test_backdate_sets_past_mtime(self):
        p = self.dir / "old.txt"
        p.write_text("x")
        decoys.backdate(p, min_days=10, max_days=20)
        age_days = (time.time() - p.stat().st_mtime) / 86400
        self.assertGreaterEqual(age_days, 9.9)
        self.assertLessEqual(age_days, 20.1)


class TestDebouncer(unittest.TestCase):
    def test_suppresses_within_cooldown(self):
        now = [100.0]
        d = Debouncer(cooldown=10, clock=lambda: now[0])
        self.assertTrue(d.should_emit("/f", "MODIFIED"))
        self.assertFalse(d.should_emit("/f", "MODIFIED"))
        self.assertFalse(d.should_emit("/f", "MODIFIED"))
        now[0] = 111.0
        self.assertTrue(d.should_emit("/f", "MODIFIED"))
        self.assertEqual(d.take_suppressed("/f", "MODIFIED"), 2)
        self.assertEqual(d.take_suppressed("/f", "MODIFIED"), 0)

    def test_pairs_are_independent(self):
        d = Debouncer(cooldown=10, clock=lambda: 0.0)
        self.assertTrue(d.should_emit("/f", "MODIFIED"))
        self.assertTrue(d.should_emit("/f", "DELETED"))
        self.assertTrue(d.should_emit("/g", "MODIFIED"))


class TestStorage(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / "events.db"

    def tearDown(self):
        self.tmp.cleanup()

    def _ev(self, etype="MODIFIED", path="/tmp/decoy.xlsx"):
        return HoneyEvent(path=path, event_type=etype, system={"hostname": "pi"})

    def test_insert_and_recent(self):
        store = EventStore(self.db)
        store.insert(self._ev("MODIFIED"))
        store.insert(self._ev("DELETED"))
        rows = store.recent(10)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["event_type"], "DELETED")  # newest first
        self.assertEqual(rows[0]["system"]["hostname"], "pi")
        store.close()

    def test_counts(self):
        store = EventStore(self.db)
        for _ in range(3):
            store.insert(self._ev("MODIFIED"))
        store.insert(self._ev("DELETED", path="/other"))
        self.assertEqual(store.counts_by_type(), {"MODIFIED": 3, "DELETED": 1})
        self.assertEqual(store.counts_by_path()["/tmp/decoy.xlsx"], 3)
        self.assertEqual(store.total(), 4)
        store.close()

    def test_jsonl_writes_one_object_per_line(self):
        log = Path(self.tmp.name) / "events.jsonl"
        j = JsonlLogger(log)
        j.write(self._ev())
        j.write(self._ev("DELETED"))
        lines = log.read_text().strip().splitlines()
        self.assertEqual(len(lines), 2)
        parsed = json.loads(lines[0])
        self.assertEqual(parsed["event_type"], "MODIFIED")
        self.assertEqual(parsed["system_hostname"], "pi")


class TestDashboard(unittest.TestCase):
    def test_generate_embeds_events(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "events.db"
            store = EventStore(db)
            store.insert(HoneyEvent(path="/tmp/decoy.xlsx", event_type="MOVED"))
            store.close()
            out = dashboard.generate(db, Path(tmp) / "dash.html")
            html = out.read_text()
            self.assertIn("HONEYFILE MONITOR", html)
            self.assertIn("/tmp/decoy.xlsx", html)
            self.assertIn("MOVED", html)
            self.assertNotIn("__EVENTS__", html)


class TestWatcherIntegration(unittest.TestCase):
    """End-to-end: real watchdog observer on a temp dir."""

    def test_modify_triggers_single_debounced_event(self):
        try:
            from honeyfile import watcher
            from honeyfile.config import Config, Honeyfile
        except ImportError:
            self.skipTest("watchdog not installed")

        with tempfile.TemporaryDirectory() as tmp:
            decoy = Path(tmp) / "CreditCards.xlsx"
            decoys.make_xlsx(decoy)
            other = Path(tmp) / "innocent.txt"

            cfg = Config(
                honeyfiles=[Honeyfile(path=decoy, type="xlsx")],
                cooldown_seconds=5,
            )
            captured: list[HoneyEvent] = []
            observer = watcher.make_observer(cfg, captured.append)
            observer.start()
            try:
                time.sleep(0.5)
                with open(decoy, "ab") as f:
                    f.write(b"tamper")
                other.write_text("noise")  # non-honeyfile must not alert
                deadline = time.time() + 5
                while not captured and time.time() < deadline:
                    time.sleep(0.1)
                time.sleep(0.5)  # let any duplicate events arrive
            finally:
                observer.stop()
                observer.join()

            self.assertGreaterEqual(len(captured), 1, "no event captured")
            self.assertEqual(len(captured), 1, "debounce failed: multiple alerts")
            self.assertEqual(captured[0].event_type, "MODIFIED")
            self.assertEqual(captured[0].path, str(decoy))


if __name__ == "__main__":
    unittest.main(verbosity=2)
