// A small markdown renderer for bead text. board.py inlines it into page.html before board.js.
// Every piece of source text goes through escapeHtml, so the only tags in the output are the ones built here.

// Renders a whole bead text: headings, lists, quotes, code blocks, tables and paragraphs.
function renderMarkdown(text) {
  const lines = String(text || '').replace(/\r\n?/g, '\n').split('\n');
  return renderBlocks(lines);
}

// Renders one line of text with code, bold and italic only, for places that hold no blocks or links.
function renderInlineMarkdown(text) {
  return renderInline(String(text || ''), false);
}

const FENCE = /^\s*(`{3,}|~{3,})/;
const HEADING = /^\s{0,3}(#{1,6})\s+(.*?)(?:\s+#+)?\s*$/;
const RULE = /^\s{0,3}([-*_])(?:\s*\1){2,}\s*$/;
const QUOTE = /^\s{0,3}>\s?/;
const LIST_ITEM = /^(\s*)([-*+]|\d{1,9}[.)])\s+(.*)$/;
const TABLE_SEPARATOR = /^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$/;

// Walks the lines once and hands each run of lines to the reader of its block kind.
function renderBlocks(lines) {
  const out = [];
  let at = 0;

  while (at < lines.length) {
    const line = lines[at];
    const reader = blockReader(lines, at);

    // A blank line only ends the block before it.
    if (!line.trim()) {
      at++;
      continue;
    }

    const [html, next] = reader(lines, at);
    out.push(html);
    at = next;
  }

  return out.join('');
}

// Picks the reader for the block that starts at `at`. Paragraph is the fallback.
function blockReader(lines, at) {
  const line = lines[at];
  if (FENCE.test(line)) return readFence;
  if (HEADING.test(line)) return readHeading;
  if (RULE.test(line)) return readRule;
  if (QUOTE.test(line)) return readQuote;
  if (LIST_ITEM.test(line)) return readList;
  if (startsTable(lines, at)) return readTable;

  return readParagraph;
}

// A table needs a row with a pipe and a separator row right under it.
function startsTable(lines, at) {
  return lines[at].includes('|') && at + 1 < lines.length && lines[at + 1].includes('-')
    && TABLE_SEPARATOR.test(lines[at + 1]);
}

// A fenced code block runs to its closing fence or to the end of the text.
function readFence(lines, at) {
  const fence = FENCE.exec(lines[at])[1];
  const body = [];
  let next = at + 1;

  while (next < lines.length && !lines[next].trim().startsWith(fence)) body.push(lines[next++]);

  return ['<pre class="md-code"><code>' + escapeHtml(body.join('\n')) + '</code></pre>', next + 1];
}

function readHeading(lines, at) {
  const [, marks, text] = HEADING.exec(lines[at]);
  const level = marks.length;
  return ['<h' + level + '>' + renderInline(text, true) + '</h' + level + '>', at + 1];
}

function readRule(lines, at) {
  return ['<hr>', at + 1];
}

// The quote marker comes off each line and the rest renders as blocks of its own.
function readQuote(lines, at) {
  const inner = [];
  let next = at;

  while (next < lines.length && QUOTE.test(lines[next])) inner.push(lines[next++].replace(QUOTE, ''));

  return ['<blockquote>' + renderBlocks(inner) + '</blockquote>', next];
}

// A paragraph runs until a blank line or the start of another block. Each line break stays a line break.
function readParagraph(lines, at) {
  const text = [lines[at]];
  let next = at + 1;

  while (next < lines.length && lines[next].trim() && blockReader(lines, next) === readParagraph) {
    text.push(lines[next++]);
  }

  return ['<p>' + text.map(line => renderInline(line.trim(), true)).join('<br>') + '</p>', next];
}

// Reads the rows of a pipe table. The separator row sets each column's alignment.
function readTable(lines, at) {
  const head = tableCells(lines[at]);
  const aligns = tableCells(lines[at + 1]).map(cellAlign);
  const rows = [];
  let next = at + 2;

  while (next < lines.length && lines[next].includes('|') && lines[next].trim()) rows.push(tableCells(lines[next++]));

  const cell = (tag, text, index) => {
    const align = aligns[index] ? ' style="text-align:' + aligns[index] + '"' : '';
    return '<' + tag + align + '>' + renderInline(text, true) + '</' + tag + '>';
  };
  const row = (cells, tag) => '<tr>' + head.map((_, index) => cell(tag, cells[index] || '', index)).join('') + '</tr>';
  const body = rows.length ? '<tbody>' + rows.map(cells => row(cells, 'td')).join('') + '</tbody>' : '';

  return ['<div class="md-table"><table><thead>' + row(head, 'th') + '</thead>' + body + '</table></div>', next];
}

// Splits a table row on its pipes. A pipe inside a code span or after a backslash stays in the cell.
function tableCells(line) {
  const row = line.trim().replace(/^\|/, '');
  const cells = [''];
  let inCode = false;

  for (let at = 0; at < row.length; at++) {
    const char = row[at];
    if (char === '`') inCode = !inCode;

    if (char === '\\' && row[at + 1] === '|') {
      cells[cells.length - 1] += '|';
      at++;
    }

    else if (char === '|' && !inCode) {
      cells.push('');
    }

    else {
      cells[cells.length - 1] += char;
    }
  }

  // A closing pipe leaves one empty cell at the end.
  if (cells.length > 1 && !cells[cells.length - 1].trim()) cells.pop();

  return cells.map(cell => cell.trim());
}

function cellAlign(separator) {
  const left = separator.startsWith(':');
  const right = separator.endsWith(':');
  if (left && right) return 'center';

  return right ? 'right' : left ? 'left' : '';
}

// A list runs over item lines and the indented lines under them. Indent decides the nesting.
function readList(lines, at) {
  const items = [];
  let next = at;

  while (next < lines.length) {
    const line = lines[next];
    const item = LIST_ITEM.exec(line);

    if (item) {
      const number = parseInt(item[2], 10);
      items.push({indent: item[1].length, ordered: !Number.isNaN(number), number, lines: [item[3]]});
    }

    // An indented line under an item continues that item's text.
    else if (line.trim() && /^\s/.test(line)) {
      items[items.length - 1].lines.push(line.trim());
    }

    else {
      break;
    }

    next++;
  }

  let html = '';
  let place = 0;

  while (place < items.length) {
    const [list, after] = listHtml(items, place);
    html += list;
    place = after;
  }

  return [html, next];
}

// Builds one list from `place` on. Items two or more spaces deeper make a nested list in the item above.
function listHtml(items, place) {
  const base = items[place].indent;
  const ordered = items[place].ordered;
  const start = ordered && items[place].number !== 1 ? ' start="' + items[place].number + '"' : '';
  let html = '';

  while (place < items.length && items[place].indent >= base && items[place].ordered === ordered) {
    const item = items[place++];
    let inner = item.lines.map(line => renderInline(line, true)).join('<br>');

    while (place < items.length && items[place].indent >= base + 2) {
      const [nested, next] = listHtml(items, place);
      inner += nested;
      place = next;
    }

    html += '<li>' + inner + '</li>';

    // A sibling of another list kind starts a new list.
    if (place < items.length && items[place].indent < base) break;
  }

  const tag = ordered ? 'ol' : 'ul';
  return ['<' + tag + start + '>' + html + '</' + tag + '>', place];
}

const HOLE = '\u0000';
// [label](url), where the url may hold one level of parentheses.
const LINK = /\[([^\]]+)\]\(((?:[^()\s]|\([^()\s]*\))+)\)/g;
// A run of backticks, then the code, then the same run.
const CODE_SPAN = /(`+)([^`]|[^`][\s\S]*?[^`])\1(?!`)/g;

// Renders inline marks. Code spans, backslash escapes and links are set aside first, so their text is not
// read as marks, and come back at the end.
function renderInline(text, withLinks) {
  const kept = [];
  const keep = html => HOLE + (kept.push(html) - 1) + HOLE;
  let out = text.replaceAll(HOLE, '');

  out = out.replace(CODE_SPAN, (_, ticks, code) => keep('<code>' + escapeHtml(code.trim()) + '</code>'));
  out = out.replace(/\\([\\`*_{}[\]()#+\-.!|>~])/g, (_, mark) => keep(escapeHtml(mark)));
  out = escapeHtml(out);
  if (withLinks) out = out.replace(LINK, (whole, label, url) => keep(linkHtml(label, url)));
  out = emphasis(out);

  // A link label can hold a code span, so a restored piece can hold another hole.
  while (out.includes(HOLE)) out = out.replace(/\u0000(\d+)\u0000/g, (_, index) => kept[Number(index)]);

  return out;
}

// Bold first, so the double marks are gone before the single ones are read as italic.
function emphasis(html) {
  return html
    .replace(/\*\*(?=\S)([\s\S]*?\S)\*\*/g, '<strong>$1</strong>')
    .replace(/(^|[^\w])__(?=\S)([\s\S]*?\S)__(?!\w)/g, '$1<strong>$2</strong>')
    .replace(/\*(?=\S)([^*]*?\S)\*/g, '<em>$1</em>')
    .replace(/(^|[^\w])_(?=\S)([^_]*?\S)_(?!\w)/g, '$1<em>$2</em>');
}

// `url` is already escaped. A link that is not http, https or relative shows as its label only.
function linkHtml(label, url) {
  const text = emphasis(label);
  if (!safeUrl(url)) return text;

  return '<a href="' + url + '" target="_blank" rel="noopener noreferrer">' + text + '</a>';
}

// Allows http, https and relative links. A browser drops control characters in a scheme, so any is refused.
function safeUrl(url) {
  if (/[\u0000-\u0020\u007f]/.test(url)) return false;
  if (/^https?:\/\//i.test(url)) return true;

  return !/^[a-z][a-z0-9+.-]*:/i.test(url);
}

function escapeHtml(text) {
  return text.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}
