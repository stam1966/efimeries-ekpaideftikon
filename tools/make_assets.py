# -*- coding: utf-8 -*-
"""Ξαναγράφει το webui_assets.py από το webui/index.html (το .exe σερβίρει τη σελίδα από εκεί).
Εκτέλεση μετά από κάθε αλλαγή στη διεπαφή:  python tools/make_assets.py"""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
html = (ROOT / "webui" / "index.html").read_text(encoding="utf-8")
out = ("# -*- coding: utf-8 -*-\n"
       "# Δημιουργείται αυτόματα από webui/index.html (tools/make_assets.py). Μην το επεξεργάζεστε.\n"
       f"INDEX_HTML = {html!r}\n")
(ROOT / "webui_assets.py").write_text(out, encoding="utf-8", newline="\n")
print("webui_assets.py:", len(html), "χαρακτήρες")
