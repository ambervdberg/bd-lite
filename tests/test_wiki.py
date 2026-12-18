"""Checks the wiki pages and the built site. The build tests skip without node or npm."""

import atexit
import functools
import json
import re
import shutil
import subprocess
import tempfile
import unittest
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urljoin, urlsplit

from scripts import wiki_server
from scripts.build_pages import PAGES_URL

DOCS = wiki_server.WIKI / "src" / "content" / "docs"
BASE = "/base/"


def sidebar() -> list[dict]:
    entries = json.loads((wiki_server.WIKI / "sidebar.json").read_text(encoding="utf-8"))
    return [item for entry in entries for item in entry.get("items", [entry])]


def pages() -> list[Path]:
    return [*DOCS.rglob("*.md"), *DOCS.rglob("*.mdx")]


def build_wiki(out: Path) -> str:
    """Build the wiki into out with BASE. Returns "" or why the build cannot run here. A broken build raises."""
    ok, reason = wiki_server.build_site(wiki_server.WIKI, BASE, out)
    if ok:
        return ""
    log = out.with_name("dist.log")
    text = log.read_text(encoding="utf-8", errors="replace") if log.exists() else ""
    # A failed npm ci is a machine problem, like no network. A failed build is a wiki problem.
    if reason == wiki_server.NEEDS_NODE or not wiki_server.lock_matches(wiki_server.WIKI):
        return f"{reason}: {text[-300:]}"
    raise AssertionError(f"{reason}: {text[-2000:]}")


@functools.cache
def built() -> tuple[Path, str]:
    # Astro moves files into the build folder, which fails across filesystems such as a tmpfs /tmp.
    cache = wiki_server.WIKI / ".astro"
    cache.mkdir(exist_ok=True)
    folder = Path(tempfile.mkdtemp(dir=cache))
    atexit.register(shutil.rmtree, folder, ignore_errors=True)
    out = folder / "dist"
    return out, build_wiki(out)


class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = []
        self.elements = []

    def handle_starttag(self, tag, attrs):
        self.elements.append((tag, dict(attrs)))
        self.links += [value for name, value in attrs if name in ("href", "src", "srcset") and value]


class PageTests(unittest.TestCase):
    def test_public_links_are_absolute_and_wiki_links_match_docs_pages(self):
        root = DOCS.parents[3]
        for name in ("README.md", "RESTORE.md"):
            links = re.findall(r"\]\(([^)]+)\)", (root / name).read_text(encoding="utf-8"))
            self.assertTrue(links)
            for link in links:
                # PyPI shows these files too, where a repo-relative link breaks.
                self.assertTrue(link.startswith("https://"), link)
                if not link.startswith(PAGES_URL):
                    continue
                slug = urlsplit(link[len(PAGES_URL):]).path.strip("/") or "index"
                self.assertTrue(any(page.with_suffix("") == DOCS / slug for page in pages()), link)

    def test_each_sidebar_page_exists_with_a_description(self):
        for entry in sidebar():
            with self.subTest(slug=entry["slug"]):
                found = [path for path in pages() if path.with_suffix("") == DOCS / entry["slug"]]
                self.assertEqual(len(found), 1)
                self.assertRegex(found[0].read_text(encoding="utf-8"), r"(?m)^description: *\S")

    def test_no_page_says_bead(self):
        for page in pages():
            self.assertNotRegex(page.read_text(encoding="utf-8"), r"(?i)\bbead\b", page.name)

    def test_no_page_names_an_item_id(self):
        for page in pages():
            self.assertNotRegex(page.read_text(encoding="utf-8"), r"\bbd-lite-[a-z0-9]{3}(\.\d+)?\b", page.name)


class BuildTests(unittest.TestCase):
    def setUp(self):
        self.out, reason = built()
        if reason:
            self.skipTest(reason)

    def test_page_titles(self):
        home = (self.out / "index.html").read_text(encoding="utf-8")
        install = (self.out / "get-started/install/index.html").read_text(encoding="utf-8")
        self.assertIn("<title>bd-lite wiki</title>", home)
        self.assertIn("<title>Install | bd-lite</title>", install)

    def test_home_board_figure(self):
        home = (self.out / "index.html").read_text(encoding="utf-8")
        figure = re.search(r'<figure class="board-figure">.*?</figure>', home, re.S)
        self.assertIsNotNone(figure)
        self.assertLess(home.index("You follow and edit the same items on a"), figure.start())
        self.assertLess(figure.end(), home.index('id="if-you-use-beads-now'))
        self.assertIn("The board with sample items. Open the picture to see it full size.", figure.group())
        parser = Links()
        parser.feed(figure.group())
        self.assertEqual(len([tag for tag, _ in parser.elements if tag == "picture"]), 2)
        for theme in ("light", "dark"):
            wide = f"images/board-wide-{theme}.png"
            phone = f"images/board-phone-{theme}.png"
            self.assertIn(("a", {"href": wide, "class": f"board-shot board-shot-{theme}", "target": "_blank", "rel": "noopener"}), parser.elements)
            self.assertIn(("source", {"media": "(max-width: 56rem)", "srcset": phone}), parser.elements)
            images = [attrs for tag, attrs in parser.elements if tag == "img" and attrs.get("src") == wide]
            self.assertEqual(len(images), 1)
            self.assertEqual(images[0]["loading"], "lazy")
            self.assertEqual(images[0]["alt"], "The bd-lite board with Open, Ready, In progress and Blocked columns of sample items")
        self.assertEqual(len(parser.links), 6)
        for link in parser.links:
            self.assertFalse(urlsplit(link).scheme or urlsplit(link).netloc or link.startswith("/"), link)
            resolved = urlsplit(urljoin(BASE, link)).path
            self.assertTrue(resolved.startswith(BASE), link)
            self.assertTrue((self.out / unquote(resolved[len(BASE):])).is_file(), link)

    def test_standalone_controls(self):
        html = (self.out / "get-started/install/index.html").read_text(encoding="utf-8")
        self.assertRegex(html, r'<a[^>]*href="/base/"[^>]*class="site-title[^>]*>.*?bd-lite.*?</a>')
        self.assertIn('href="https://github.com/ambervdberg/bd-lite"', html)
        self.assertRegex(html, r"<starlight-theme-select\b[^>]*>.*?<select\b")

    def test_build_writes_pages_and_agent_files(self):
        self.assertTrue((self.out / "index.html").is_file())
        self.assertTrue((self.out / "index.md").read_text(encoding="utf-8").startswith("# "))
        self.assertTrue((self.out / "llms-full.txt").is_file())
        self.assertTrue((self.out / ".nojekyll").is_file())
        listing = (self.out / "llms.txt").read_text(encoding="utf-8")
        for entry in sidebar():
            self.assertIn(f"[{entry['label']}](", listing)

    def test_inline_flags_stay_together_and_code_blocks_are_unchanged(self):
        html = (self.out / "how-it-works/board/index.html").read_text(encoding="utf-8")
        self.assertIn('<code dir="auto"><span class="nowrap">--force</span></code>', html)
        for page in self.out.rglob("*.html"):
            for pre in re.findall(r"<pre\b.*?</pre>", page.read_text(encoding="utf-8"), re.S):
                self.assertNotIn('class="nowrap"', pre)
        full = (self.out / "llms-full.txt").read_text(encoding="utf-8")
        self.assertIn("`--force`", full)
        self.assertIn("/api/admin/replace-repos", full)
        self.assertNotIn('class="nowrap"', full)

    def test_llms_links_resolve(self):
        listing = (self.out / "llms.txt").read_text(encoding="utf-8")
        links = re.findall(r"\]\(([^)]+)\)", listing)
        self.assertTrue(links)
        self.assertIn("./llms-full.txt", links)
        self.assertIn("./llms-small.txt", links)
        for link in links:
            self.assertTrue(link.startswith("./"), link)
            self.assertTrue((self.out / unquote(urlsplit(link).path)).is_file(), link)

    def test_raw_markdown_links_resolve(self):
        for page in self.out.rglob("*.md"):
            body = re.sub(r"```.*?```|~~~.*?~~~", "", page.read_text(encoding="utf-8"), flags=re.S)
            for link in re.findall(r"\]\(([^)]+)\)", body):
                if urlsplit(link).scheme or link.startswith("#"):
                    continue
                resolved = urlsplit(urljoin(BASE + page.relative_to(self.out).as_posix(), link)).path
                self.assertTrue(resolved.startswith(BASE), (page, link))
                target = self.out / unquote(resolved[len(BASE):])
                self.assertTrue(target.is_file() or (target / "index.html").is_file(), (page, link))

    def test_built_links_resolve(self):
        broken = []
        for page in self.out.rglob("*.html"):
            parser = Links()
            parser.feed(page.read_text(encoding="utf-8"))
            for link in parser.links:
                path = unquote(urlsplit(link).path)
                if urlsplit(link).netloc or not path or path.startswith("#"):
                    continue
                if path.startswith("/"):
                    if not path.startswith(BASE):
                        broken.append((page.relative_to(self.out).as_posix(), link))
                        continue
                    target = self.out / path[len(BASE):]
                else:
                    target = page.parent / path
                if not (target.is_file() or (target / "index.html").is_file()):
                    broken.append((page.relative_to(self.out).as_posix(), link))
        self.assertEqual(broken, [])


# Runs the team page module against a fake DOM and prints what its two handlers did.
PAGE_JS_PROBE = """
const node = () => ({style: {}, on: {}, addEventListener(type, fn) { this.on[type] = fn; },
  getBoundingClientRect: () => ({top: 0})});
const windowOn = {};
globalThis.window = {innerHeight: 500, addEventListener: (type, fn) => { windowOn[type] = fn; },
  removeEventListener: (type) => { delete windowOn[type]; }};
globalThis.location = {origin: 'http://here'};
globalThis.ResizeObserver = class { observe() {} disconnect() {} };
const frame = node();
const clicked = [];
frame.contentWindow = {focus() {}};
frame.contentDocument = {...node(), querySelector: () => ({click: () => clicked.push('search')})};
globalThis.document = {createElement: (tag) => tag === 'iframe' ? frame : {}, getElementById: () => ({})};
const {mount} = await import(process.argv[1]);
const cleanup = mount({append() {}});
windowOn.keydown({ctrlKey: true, key: 'k', preventDefault() {}});
windowOn.keydown({key: 'k'});
frame.on.load();
const targets = ['http://elsewhere', 'http://here'].map((origin) => {
  const link = {origin};
  frame.contentDocument.on.click({target: {closest: () => link}});
  return link.target ?? '';
});
cleanup();
console.log(JSON.stringify({clicked, targets, left: Object.keys(windowOn)}));
"""


class PageScriptTests(unittest.TestCase):
    def test_theme_provider(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node is missing")
        source = (wiki_server.WIKI / "src/components/ThemeProvider.astro").read_text(encoding="utf-8")
        script = re.search(r"<script is:inline>(.*?)</script>", source, re.S).group(1)
        probe = r'''
import assert from 'node:assert/strict';
import vm from 'node:vm';
const script = process.argv[1];
function run({stored, light = false, framed = false, parentTheme = 'light', throws = false}) {
  const dataset = {};
  const system = {matches: light, addEventListener(type, fn) { this.change = fn; }};
  const parent = {document: {documentElement: {dataset: {theme: parentTheme}}},
    addEventListener(type, fn) { this[type] = fn; }};
  let reads = 0;
  const window = {matchMedia: () => system};
  window.parent = framed ? parent : window;
  vm.runInNewContext(script, {window, document: {documentElement: {dataset}},
    localStorage: {getItem() { reads++; if (throws) throw Error('storage blocked'); return stored; }}});
  return {dataset, system, parent, reads};
}
for (const stored of ['light', 'dark']) {
  const {dataset, system} = run({stored, light: stored !== 'light'});
  assert.equal(dataset.theme, stored);
  assert.ok(!('framed' in dataset));
  system.matches = !system.matches;
  system.change();
  assert.equal(dataset.theme, stored);
}
for (const stored of ['', null]) {
  const {dataset, system} = run({stored});
  assert.equal(dataset.theme, 'dark');
  system.matches = true;
  system.change();
  assert.equal(dataset.theme, 'light');
}
const blocked = run({throws: true, light: true});
assert.equal(blocked.dataset.theme, 'light');
blocked.system.matches = false;
blocked.system.change();
assert.equal(blocked.dataset.theme, 'dark');
const framed = run({framed: true, stored: 'dark'});
assert.equal(framed.dataset.theme, 'light');
assert.equal(framed.dataset.framed, '');
assert.equal(framed.reads, 0);
framed.parent.document.documentElement.dataset.theme = 'dark';
framed.parent.themechange();
assert.equal(framed.dataset.theme, 'dark');
framed.system.matches = true;
framed.system.change();
assert.equal(framed.dataset.theme, 'dark');
'''
        done = subprocess.run(
            [node, "--input-type=module", "-e", probe, script],
            capture_output=True, text=True, timeout=60,
        )
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_markdown_transforms(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node is missing")
        probe = r'''
import assert from 'node:assert/strict';
import { markdownToHtml } from 'satteri';
import nowrap from './src/inline-code-nowrap.js';
import { resolveMarkdownLinks } from './src/markdown-links.js';
const short = '-' + 'x'.repeat(23);
const long = '-' + 'x'.repeat(24);
const source = `Use \`bd --force ${short} ${long} plain /a-long/path/that/keeps/wrapping\`\n\n`;
const block = '```sh\nbd --force\n```\n';
const render = (text, hastPlugins = []) => markdownToHtml(text, { hastPlugins }).html;
assert.equal(render(block, [nowrap]), render(block));
assert.equal(render('<pre><b><code>--force</code></b></pre>', [nowrap]), render('<pre><b><code>--force</code></b></pre>'));
const html = render(source, [nowrap]);
assert.ok(html.includes('<span class="nowrap">--force</span>'));
assert.ok(html.includes(`<span class="nowrap">${short}</span>`));
assert.ok(!html.includes(`<span class="nowrap">${long}</span>`));
assert.ok(html.includes('plain /<span class="nowrap">a-long</span>/<wbr>path/<wbr>that/<wbr>keeps/<wbr>wrapping</code>'));
assert.ok(render('`/api/admin/replace-repos`', [nowrap]).includes('<code>/api/<wbr>admin/<wbr><span class="nowrap">replace-repos</span></code>'));
assert.ok(render('`https://a.io/x,y/`', [nowrap]).includes('<code>https://a.io/<wbr>x,<wbr>y/</code>'));
const unchanged = '[web](https://example.com) [http](http://example.com) [mail](mailto:a@example.com) [anchor](#here) [root](/root/)';
const code = '```md\n[x](../restore/)\n```\n\n    [x](../restore/)\n\n`[x](../restore/)`';
assert.equal(resolveMarkdownLinks(unchanged + '\n\n' + code, '/base/guides/backup/'), unchanged + '\n\n' + code);
assert.equal(resolveMarkdownLinks('é [Restore](../restore/?q=1#here)', '/base/guides/backup/'), 'é [Restore](/base/guides/restore/?q=1#here)');
assert.equal(resolveMarkdownLinks('[Home](guides/backup/) [llms](llms.txt)', '/base/'), '[Home](/base/guides/backup/) [llms](/base/llms.txt)');
assert.equal(resolveMarkdownLinks('[x][ref]\n\n[ref]: ../restore/ "Restore"', '/base/guides/backup/'), '[x][ref]\n\n[ref]: /base/guides/restore/ "Restore"');
'''
        done = subprocess.run(
            [node, "--input-type=module", "-e", probe], cwd=wiki_server.WIKI,
            capture_output=True, text=True, timeout=60,
        )
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_search_shortcut_and_outside_links(self):
        node = shutil.which("node")
        page = next(Path(__file__).resolve().parents[1].glob(".*/pages/wiki/page.js"), None)
        if not node or not page:
            self.skipTest("node or the team page is missing")
        done = subprocess.run(
            [node, "--input-type=module", "-e", PAGE_JS_PROBE, page.as_uri()],
            capture_output=True, text=True, timeout=60,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(
            json.loads(done.stdout),
            {"clicked": ["search"], "targets": ["_blank", ""], "left": []},
        )


if __name__ == "__main__":
    unittest.main()
