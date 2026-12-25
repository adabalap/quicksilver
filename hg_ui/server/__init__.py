"""Quicksilver web server, split by area.

Import order matters only in that `core` comes first (it creates the Flask `app`);
importing a route module registers its routes. Dependencies run one way:
core <- highlights/fts/notes_common/settings <- dbinit/trash/actions/attachments/search ...
(no cycles — `python3 tools/check_imports.py`-style checks live in structure_test.py).
"""
MODULES = ("core", "words", "marks", "highlights", "edits", "textfix", "fts", "askq", "when", "dbinit", "notes_common", "settings", "search", "recall",
           "trash", "routes_notes", "actions", "followups", "bills", "today", "changes", "captures", "saved", "share_in", "attachments", "importexport", "ask", "story",
           "insights", "home", "dashboard", "system", "cli")
