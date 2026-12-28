"""The browser part, read as text: nothing outside our own files, no way for text to become code, no leftovers."""
from __future__ import annotations

import re
import unittest
from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "web"
FILES = sorted([*WEB.glob("js/*.js"), *WEB.glob("js/pages/*.js")])


def names(imported: str) -> list[str]:
    return [x.split(" as ")[-1].strip() for x in imported.split(",") if x.strip()]


class Web(unittest.TestCase):
    def test_there_is_something_to_check(self):
        self.assertGreater(len(FILES), 25)

    def test_every_import_exists_and_is_used(self):
        for f in FILES:
            t = f.read_text("utf-8")
            for m in re.finditer(r'^import \{([^}]+)\} from "([^"]+)";$', t, re.M):
                src = (f.parent / m[2]).resolve() if m[2].startswith(".") else WEB / m[2].lstrip("/")
                self.assertTrue(src.is_file(), f"{f.name} asks for {m[2]}")
                rest, there = t.replace(m[0], ""), src.read_text("utf-8")
                for n in names(m[1]):
                    self.assertRegex(rest, rf"(?:(?<![\w$.])|(?<=\.\.\.)){re.escape(n)}(?![\w])", f"{f.name} imports {n} and never uses it")
                    self.assertTrue(re.search(rf"export (?:async )?(?:const|let|function\*?|class) (?:\w+ = [^;]*?, )?{re.escape(n)}(?![\w$])", there) or re.search(rf"export \{{[^}}]*(?<![\w$]){re.escape(n)}(?![\w$])", there), f"{f.name} imports {n}, which {src.name} does not have")

    def test_text_can_never_become_code(self):
        bad = re.compile(r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|\beval\(|new Function|srcdoc|javascript:")
        for f in FILES:
            self.assertIsNone(bad.search(f.read_text("utf-8")), f.name)

    def test_nothing_is_loaded_from_elsewhere(self):
        for f in [*FILES, WEB / "index.html", WEB / "style.css"]:
            for u in re.findall(r"""(?:src|href|from|import|url)\s*[=(]?\s*["'(]?(https?://[^"')\s]+)""", f.read_text("utf-8")):
                self.fail(f"{f.name} loads {u}")
        self.assertNotRegex((WEB / "index.html").read_text("utf-8"), r"<style|style=|<script(?![^>]*src=)|onclick")

    def test_every_page_of_the_menu_exists(self):
        shell = (WEB / "js/shell.js").read_text("utf-8")
        keys = re.findall(r'\bP\("(\w+)", "', shell)
        self.assertGreater(len(keys), 15)
        for k in keys:
            self.assertTrue((WEB / f"js/pages/{k}.js").exists(), f"page {k}")

    def test_the_name_stands_in_one_place(self):
        """The product's name can be changed in a minute. That only works while nothing repeats it."""
        from attn.brand import NAME, SLUG
        root = WEB.parent
        self.assertEqual((NAME, SLUG), ("Attention God’s Eye", "attention-gods-eye"))
        self.assertIn(f'export const NAME = "{NAME}";', (WEB / "js/brand.js").read_text("utf-8"))
        self.assertIn(f"<title>{NAME}</title>", (WEB / "index.html").read_text("utf-8"))
        may, seen = {"attn/brand.py", "web/js/brand.js", "web/index.html"}, 0
        for d in ("attn", "gateway", "web", "tools", "checks", "packaging"):
            for f in (root / d).rglob("*"):
                if f.suffix in (".py", ".js", ".html", ".css", ".json", ".sql", ".md", ".txt", ".sh") and "vendor" not in f.parts:
                    text, name, seen = f.read_text("utf-8"), str(f.relative_to(root)), seen + 1
                    self.assertNotRegex(text, r"(?i)attention[ -]?(?:god(?!['’]?s)|28)", name)
                    if name not in may:
                        self.assertNotIn(NAME, text, f"{name} repeats the name instead of asking for it")
        self.assertGreater(seen, 120)

    def test_every_next_step_leads_somewhere(self):
        """The server names what to press against a problem. A button that leads nowhere is worse than none."""
        from attn.server import actions, changes, updates, workflow  # noqa: F401  (each of them adds its buttons)
        ACTS = actions.ACTS
        seen = 0
        for f in (WEB.parent / "attn").rglob("*.py"):
            text = f.read_text("utf-8")
            for m in re.finditer(r'"label": "([^"]+)", "(view|do)": "([a-z_.]+)"', text):
                seen += 1
                ok = (WEB / f"js/pages/{m[3]}.js").exists() if m[2] == "view" else m[3] in ACTS
                self.assertTrue(ok, f"{f.name}: “{m[1]}” leads to {m[2]} {m[3]}")
        self.assertGreater(seen, 40)


if __name__ == "__main__":
    unittest.main()
