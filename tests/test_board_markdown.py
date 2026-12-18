"""Page script tests of the board's markdown renderer (board_assets/markdown.js) and where the panel uses it."""

from test_board_page import CARD, OPEN, detail_routes, issue, page, routes

from page_script import PageScriptCase, run_page

RENDER = "const render = page('renderMarkdown'); return data.map(text => render(text));"


def rendered(texts: list[str]) -> list[str]:
    return run_page(page(), RENDER, routes(), texts)


class MarkdownBlocksTest(PageScriptCase):
    def test_blocks(self):
        cases = {
            "# Title\n### Small": "<h1>Title</h1><h3>Small</h3>",
            "one\ntwo\n\nthree": "<p>one<br>two</p><p>three</p>",
            "- a\n- b\n  - c\n  - d\n- e": "<ul><li>a</li><li>b<ul><li>c</li><li>d</li></ul></li><li>e</li></ul>",
            "1. one\n2. two": "<ol><li>one</li><li>two</li></ol>",
            "3. three\n4. four": '<ol start="3"><li>three</li><li>four</li></ol>',
            "- item\n  more of it": "<ul><li>item<br>more of it</li></ul>",
            "```js\nconst a = '<b>';\n```": '<pre class="md-code"><code>const a = &#39;&lt;b&gt;&#39;;</code></pre>',
            "> quoted **x**\n> more": "<blockquote><p>quoted <strong>x</strong><br>more</p></blockquote>",
            "---": "<hr>",
            "| a | b |\n|:--|--:|\n| 1 | `x|y` |": '<div class="md-table"><table><thead><tr><th style="text-align:left">a'
                                                  '</th><th style="text-align:right">b</th></tr></thead><tbody><tr>'
                                                  '<td style="text-align:left">1</td><td style="text-align:right">'
                                                  "<code>x|y</code></td></tr></tbody></table></div>",
        }
        for (source, html), got in zip(cases.items(), rendered(list(cases))):
            with self.subTest(source=source):
                self.assertEqual(got, html)

    def test_inline_marks(self):
        cases = {
            "**bold** and *it* and _it_ and __b__": "<p><strong>bold</strong> and <em>it</em> and <em>it</em> and "
                                                    "<strong>b</strong></p>",
            "a `co*de*` span": "<p>a <code>co*de*</code> span</p>",
            "snake_case_name stays": "<p>snake_case_name stays</p>",
            r"\*not italic\*": "<p>*not italic*</p>",
        }
        for (source, html), got in zip(cases.items(), rendered(list(cases))):
            with self.subTest(source=source):
                self.assertEqual(got, html)


class MarkdownSafetyTest(PageScriptCase):
    def test_html_in_the_text_shows_as_text(self):
        got = rendered(['<script>alert(1)</script> <img src=x onerror="alert(1)">'])
        self.assertEqual(got, ["<p>&lt;script&gt;alert(1)&lt;/script&gt; &lt;img src=x onerror=&quot;alert(1)&quot;"
                               "&gt;</p>"])

    def test_links_allow_http_https_and_relative_only(self):
        link = '<a href="{}" target="_blank" rel="noopener noreferrer">{}</a>'
        cases = {
            "[ok](https://x.com/?a=1&b=2)": "<p>" + link.format("https://x.com/?a=1&amp;b=2", "ok") + "</p>",
            "[web](http://x.com)": "<p>" + link.format("http://x.com", "web") + "</p>",
            "[rel](/board?repo=a)": "<p>" + link.format("/board?repo=a", "rel") + "</p>",
            "[bad](javascript:alert(1))": "<p>bad</p>",
            "[shout](JAVASCRIPT:alert(1))": "<p>shout</p>",
            "[data](data:text/html,x)": "<p>data</p>",
            "[mail](mailto:a@b.c)": "<p>mail</p>",
            '[quote](https://a.com/"onmouseover="x)': "<p>" + link.format("https://a.com/&quot;onmouseover=&quot;x",
                                                                          "quote") + "</p>",
        }
        for (source, html), got in zip(cases.items(), rendered(list(cases))):
            with self.subTest(source=source):
                self.assertEqual(got, html)

    def test_a_scheme_split_by_a_tab_is_refused(self):
        self.assertEqual(rendered(["[x](java\tscript:alert(1))"]), ["<p>[x](java\tscript:alert(1))</p>"])

    def test_card_titles_get_inline_marks_only(self):
        evil = '**Fix** `<b>` [l](http://x) <img src=x onerror="window.hacked=1">'
        result = run_page(page(), CARD + r"""
          const title = card('dm-x1').querySelector('.title');
          return {html: title.innerHTML, links: title.querySelectorAll('a').length,
                  images: document.querySelectorAll('.card img').length, hacked: window.hacked || 0};
        """, routes([issue("dm-x1", evil)]))
        self.assertEqual(result["html"], "<strong>Fix</strong> <code>&lt;b&gt;</code> [l](http://x) &lt;img src=x "
                                         'onerror="window.hacked=1"&gt;')
        self.assertEqual((result["links"], result["images"], result["hacked"]), (0, 0, 0))


class PanelMarkdownTest(PageScriptCase):
    def panel(self, script: str, **fields) -> dict:
        answer = detail_routes()
        answer["/api/r/demo/list"] = {"body": [issue("dm-a1", "Open task", labels=["ui"], **fields)]}
        return run_page(page(), OPEN + script, answer)

    def test_the_description_shows_rendered_with_an_edit_button(self):
        result = self.panel(r"""
          return {view: $('d-description-view').innerHTML, box: $('d-description').hidden,
                  edit: $('d-description-edit').hidden, bar: $('d-cancel-edit').closest('.save-bar').hidden,
                  scripts: $('detail').querySelectorAll('script, img').length};
        """, description="**Hi**\n<script>window.hacked=1</script><img src=x onerror=\"window.hacked=1\">")
        self.assertEqual(result, {"view": "<p><strong>Hi</strong><br>&lt;script&gt;window.hacked=1&lt;/script&gt;"
                                          '&lt;img src=x onerror="window.hacked=1"&gt;</p>',
                                  "box": True, "edit": False, "bar": True, "scripts": 0})

    def test_edit_swaps_in_the_text_box_and_cancel_drops_the_typing(self):
        result = self.panel(r"""
          click($('d-description-edit'));
          const editing = {box: $('d-description').hidden, view: $('d-description-view').hidden,
                           focus: document.activeElement.id};
          type($('d-description'), 'changed');
          editing.bar = $('d-cancel-edit').closest('.save-bar').hidden;
          click($('d-cancel-edit'));
          return {editing, box: $('d-description').hidden, value: $('d-description').value,
                  view: $('d-description-view').textContent,
                  posts: requests.filter(r => r.method === 'POST').length};
        """, description="Body *text*")
        self.assertEqual(result, {"editing": {"box": False, "view": True, "focus": "d-description", "bar": False},
                                  "box": True, "value": "Body *text*", "view": "Body text", "posts": 0})

    def test_edit_puts_the_caret_at_the_start_and_brings_the_heading_into_view(self):
        result = self.panel(r"""
          let scrolled = null;
          const head = $('d-acceptance-edit').parentElement;
          head.scrollIntoView = options => { scrolled = options; };
          click($('d-acceptance-edit'));
          return {caret: [$('d-acceptance').selectionStart, $('d-acceptance').selectionEnd], scrolled};
        """, acceptance_criteria="Some long text")
        self.assertEqual(result, {"caret": [0, 0], "scrolled": {"block": "start"}})

    def test_save_sends_the_text_and_shows_it_rendered(self):
        result = self.panel(r"""
          click($('d-acceptance-edit'));
          type($('d-acceptance'), '- [x] done');
          click($('d-save'));
          await settle();
          const sent = requests.filter(r => r.method === 'POST').map(r => r.body.set);
          return {sent, box: $('d-acceptance').hidden, view: $('d-acceptance-view').innerHTML};
        """)
        self.assertEqual(result, {"sent": [{"acceptance_criteria": "- [x] done"}], "box": True,
                                  "view": "<ul><li>[x] done</li></ul>"})

    def test_design_and_notes_show_rendered_and_hide_when_empty(self):
        result = self.panel(r"""
          return {design: $('d-design').innerHTML, designShown: !$('d-design-block').hidden,
                  notesShown: !$('d-notes-block').hidden};
        """, design="Use `rank`")
        self.assertEqual(result, {"design": "<p>Use <code>rank</code></p>", "designShown": True, "notesShown": False})

    def test_comments_render_as_markdown(self):
        answer = detail_routes()
        answer["/api/r/demo/comments"] = {"body": [{"id": "c1", "issue_id": "dm-a1", "author": "Claude",
                                                    "text": "See **this**", "created_at": "2026-10-11T10:00:00Z"}]}
        result = run_page(page(), OPEN + "return $('d-comments').querySelector('.md').innerHTML;", answer)
        self.assertEqual(result, "<p>See <strong>this</strong></p>")
