"""The Help center: every guide parses, links resolve, screens have guides,
and nothing points away from ByteBunker's own products."""
import os
import re
import sys
import unittest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
HELP = os.path.join(ROOT, "docs", "help")


def guides():
    out = {}
    for name in sorted(os.listdir(HELP)):
        if name.endswith(".md"):
            with open(os.path.join(HELP, name), encoding="utf-8") as f:
                text = f.read()
            meta = dict(l.split(":", 1) for l in text.split("---")[1].strip().splitlines())
            out[meta["id"].strip()] = {"meta": {k.strip(): v.strip() for k, v in meta.items()}, "text": text, "file": name}
    return out


class HelpTest(unittest.TestCase):
    def test_front_matter_and_links(self):
        g = guides()
        self.assertGreater(len(g), 10)
        with open(os.path.join(ROOT, "public", "console.js"), encoding="utf-8") as f:
            screens = re.search(r"const screens = \[([^\]]+)\]", f.read()).group(1)
        screens = set(re.findall(r'"([a-z]+)"', screens))
        for gid, info in g.items():
            self.assertTrue(info["meta"].get("title"), gid)
            for target in re.findall(r"\]\(help:([a-z0-9-]+)\)", info["text"]):
                self.assertIn(target, g, "%s links to a missing guide %s" % (info["file"], target))
            for target in re.findall(r"\]\(#([a-z]+)\)", info["text"]):
                self.assertIn(target, screens, "%s links to a missing screen %s" % (info["file"], target))
            if info["meta"].get("screen"):
                self.assertIn(info["meta"]["screen"], screens, info["file"])

    def test_every_screen_has_a_guide(self):
        g = guides()
        with_guides = {i["meta"].get("screen") for i in g.values()}
        for screen in ("playground", "sessions", "projects", "gateways", "models", "evals", "workflows", "jobs", "agents",
                       "mcp", "skills", "plugins", "cluster", "usage", "traces", "health", "audit", "settings", "recipes"):
            self.assertIn(screen, with_guides, "no guide for the %s screen" % screen)

    def test_only_our_products_and_no_private_addresses(self):
        from urllib.parse import urlparse
        # Generic patterns only: a tailnet address (100.64.0.0/10), a private
        # 172.16-31 or 10.x address, a MagicDNS name. Names that are private
        # (hosts, users) stay out of this public file: list them one per line
        # in tests/private-words.txt, which git ignores, and they are checked too.
        pats = [r"litellm", r"ollama", r"lm studio", r"spark-1",
                r"\b100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7])\.\d{1,3}\.\d{1,3}\b",
                r"\b172\.(?:1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3}\b", r"\b10\.\d{1,3}\.\d{1,3}\.\d{1,3}\b",
                r"\.ts\.net\b"]
        private = os.path.join(os.path.dirname(os.path.abspath(__file__)), "private-words.txt")
        if os.path.exists(private):
            pats += [re.escape(w.strip()) for w in open(private, encoding="utf-8") if w.strip()]
        words = re.compile("|".join(pats), re.I)
        for gid, info in guides().items():
            body = info["text"]
            self.assertEqual(words.findall(body), [], info["file"])
            for url in re.findall(r"https?://[^\s)`\"']+", body):
                host = urlparse(url).hostname or ""
                ok = (host.startswith("192.0.2.") or host in ("127.0.0.1", "localhost")
                      or host == "bytebunkerlabs.ai" or host.endswith(".bytebunkerlabs.ai"))
                self.assertTrue(ok, "%s points away from ByteBunker: %s" % (info["file"], url))


    def test_the_screens_link_only_to_bytebunkerlabs(self):
        """A link on a screen goes to bytebunkerlabs.ai (or ByteBunker's GitHub), never to a page
        served by the app itself, which opens at 127.0.0.1."""
        from urllib.parse import urlparse
        root = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "public")
        html = open(os.path.join(root, "index.html"), encoding="utf-8").read()
        for href in re.findall(r'<a[^>]*\shref="([^"]+)"', html):
            host = urlparse(href).hostname or ""
            self.assertTrue(host == "bytebunkerlabs.ai" or host.endswith(".bytebunkerlabs.ai")
                            or href.startswith("https://github.com/bytebunkerlabs/"),
                            "index.html links to %s" % href)
        self.assertEqual([f for f in os.listdir(root) if f.endswith(".html")], ["index.html"])


if __name__ == "__main__":
    unittest.main()
