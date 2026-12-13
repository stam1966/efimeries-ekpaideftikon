# -*- coding: utf-8 -*-
"""Αυτόματοι έλεγχοι: αργίες, ισοκατανομή στους τρεις τρόπους παραγωγής, συγχρονισμός διεπαφής.
Εκτέλεση:  python -m unittest discover -s tests -v   (τρέχει σε προσωρινό φάκελο, δεν αγγίζει δεδομένα)"""
import os
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
_TMP = tempfile.mkdtemp(prefix="efimeries_test_")
os.environ["SCHOOLAPPS_CONFIG"] = str(Path(_TMP) / "suite.json")
import app  # noqa: E402
import faulthandler  # noqa: E402

# Κανένα παράθυρο Windows στους ελέγχους: τα μηνύματα μαζεύονται και οι ερωτήσεις απαντώνται «Ναι».
app.messagebox.collector = []

# Αν κάτι κολλήσει (π.χ. στο CI), μετά από 5' τυπώνεται πού βρίσκεται κάθε νήμα και ο έλεγχος σταματά.
faulthandler.dump_traceback_later(300, exit=True)


class Holidays(unittest.TestCase):
    def test_orthodox_easter(self):
        for y, d in ((2025, date(2025, 4, 20)), (2026, date(2026, 4, 12)), (2027, date(2027, 5, 2)), (2028, date(2028, 4, 16))):
            self.assertEqual(app.orthodox_easter(y), d)

    def test_school_holidays_2026(self):
        h = {label: (a, z) for a, z, label in app.school_holidays(2026)}
        self.assertEqual(h["Διακοπές Χριστουγέννων"], (date(2026, 12, 24), date(2027, 1, 7)))
        self.assertEqual(h["Καθαρά Δευτέρα"], (date(2027, 3, 15), date(2027, 3, 15)))
        self.assertEqual(h["Διακοπές Πάσχα"], (date(2027, 4, 26), date(2027, 5, 7)))   # Μ. Δευτέρα – Παρασκευή Διακαινησίμου
        self.assertNotIn("Πρωτομαγιά", h)             # 1/5/2027 μέσα στις διακοπές του Πάσχα
        self.assertNotIn("Τριών Ιεραρχών", h)         # εργάσιμη
        self.assertTrue(all(a.weekday() < 5 for a, z, _ in app.school_holidays(2026) if a == z))

    def test_new_year_gets_holidays_once_and_no_overlaps(self):
        db = app.DB(Path(_TMP) / "h.db", "2026-2027")
        n = db.conn.execute("SELECT COUNT(*) FROM exceptions").fetchone()[0]
        self.assertGreaterEqual(n, 5)
        added, skipped = db.add_school_holidays()
        self.assertEqual(added, [])                    # δεύτερη φορά: τίποτα διπλό
        self.assertTrue(skipped)
        self.assertEqual(db.get_setting("school_name"), "")
        db.close()


class Fairness(unittest.TestCase):
    """Όσοι συμμετέχουν έχουν ίσα σύνολα, όσες ημέρες κι αν έρχονται (απόφαση του σχολείου, 12/2026)."""

    @classmethod
    def setUpClass(cls):
        root = Path(_TMP) / "store"
        app.load_storage_root = lambda: root
        cls.a = app.EfimeriesApp()
        assert cls.a.ok
        db = cls.a.db
        db.set_setting("start_date", "2026-09-11")
        db.set_setting("end_date", "2026-11-27")
        days = [(1, 1, 1, 1, 1)] * 8 + [(0, 1, 0, 0, 0), (1, 0, 1, 0, 0), (0, 0, 0, 1, 1)]
        for i, d in enumerate(days):
            db.conn.execute("INSERT INTO teachers(name,participates,active,mon,tue,wed,thu,fri) VALUES(?,?,?,?,?,?,?,?)",
                            (f"Εκπ{i:02d}", 1, 1, *d))
        db.conn.execute("INSERT INTO teachers(name,participates,active,mon,tue,wed,thu,fri) VALUES('Εκτός',0,1,1,1,1,1,1)")
        ivs = [r["id"] for r in db.intervals(True)]
        areas = [r["id"] for r in db.areas(True)]
        sh = [r["id"] for r in db.shifts(True)]
        cls.a._save_shift_maps(sh[0], {"general": ivs[:2], "overrides": {}, "areas": areas})
        cls.a._save_shift_maps(sh[1], {"general": ivs[2:], "overrides": {}, "areas": areas})
        db.conn.commit()

    @classmethod
    def tearDownClass(cls):
        cls.a._release_storage_lock()
        cls.a.db.close()

    def run_mode(self, mode):
        a = self.a
        a.db.set_setting("mode", mode)
        a.mode_var.set(mode)
        a.regenerate_scope_var.set("all")
        a._generate_schedule_impl()
        rows = a.db.conn.execute("SELECT t.name, t.participates, COUNT(a.id) c, COALESCE(SUM(a.minutes),0) m FROM teachers t "
                                 "LEFT JOIN assignments a ON a.teacher_id=t.id GROUP BY t.id").fetchall()
        return {r["name"]: (r["participates"], r["c"], r["m"]) for r in rows}

    def assert_equal_totals(self, res, idx, tol):
        part = [v[idx] for v in res.values() if v[0]]
        self.assertTrue(min(part) > 0)
        self.assertLessEqual(max(part) - min(part), tol, res)
        self.assertEqual(res["Εκτός"][1], 0)          # όποιος δεν συμμετέχει δεν παίρνει εφημερία

    def test_daily(self):
        self.assert_equal_totals(self.run_mode("daily"), 1, 1)

    def test_breaks(self):
        res = self.run_mode("breaks")
        longest = max(app.minutes_between(r["start_time"], r["end_time"]) for r in self.a.db.intervals(True))
        self.assert_equal_totals(res, 2, longest)

    def test_shifts(self):
        self.assert_equal_totals(self.run_mode("shifts"), 1, 1)

    def test_no_duty_on_holidays(self):
        self.run_mode("daily")
        n = self.a.db.conn.execute("SELECT COUNT(*) FROM assignments WHERE d='2026-10-28'").fetchone()[0]
        self.assertEqual(n, 0)


class Suite(unittest.TestCase):
    """Κοινές ρυθμίσεις και χρώματα με το «Ωρολόγιο Σχολείου»."""

    def test_prefs_shared_and_preserved(self):
        app.set_suite_pref("scale", "large", app.SCALES)
        app.set_suite_theme("dark")
        self.assertEqual(app.suite_pref("scale", app.SCALES), "large")   # η αλλαγή θέματος δεν σβήνει το μέγεθος
        self.assertEqual(app.suite_theme(), "dark")
        app.set_suite_pref("scale", "huge", app.SCALES)                  # άγνωστη τιμή: αγνοείται
        self.assertEqual(app.suite_pref("scale", app.SCALES), "large")
        app.set_suite_pref("scale", "normal", app.SCALES)
        app.set_suite_theme("light")

    def test_teacher_colors_follow_orologio(self):
        import json
        d = app.suite_common_dir()
        d.mkdir(parents=True, exist_ok=True)
        f = d / "orologio.json"
        f.write_text(json.dumps({"format": "orologio-snapshot", "teachers": [{"name": "Παπαδοπούλου Μαρία", "color": "#12ab34"}]}), encoding="utf-8")
        try:
            c = app.teacher_colors(["ΠΑΠΑΔΟΠΟΥΛΟΥ  ΜΑΡΙΑ", "Άλλος Εκπαιδευτικός"])
            self.assertEqual(c["ΠΑΠΑΔΟΠΟΥΛΟΥ  ΜΑΡΙΑ"], "#12AB34")        # ίδιο πρόσωπο χωρίς τόνους/κεφαλαία/διπλά κενά
            self.assertIn(c["Άλλος Εκπαιδευτικός"], app.PALETTE)
            self.assertEqual(c, app.teacher_colors(["ΠΑΠΑΔΟΠΟΥΛΟΥ  ΜΑΡΙΑ", "Άλλος Εκπαιδευτικός"]))   # σταθερό
        finally:
            f.unlink()


class Assets(unittest.TestCase):
    def test_webui_assets_in_sync(self):
        import webui_assets
        html = (ROOT / "webui" / "index.html").read_text(encoding="utf-8")
        self.assertEqual(webui_assets.INDEX_HTML, html, "Τρέξτε: python tools/make_assets.py")
        self.assertEqual(sorted(webui_assets.FONTS), ["literata.ttf", "manrope.ttf"])


if __name__ == "__main__":
    unittest.main()
