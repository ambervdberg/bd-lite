import { markdownToMdast } from 'satteri';

export function resolveMarkdownLinks(body, pagePath) {
  const edits = [];
  function visit(node) {
    if (['link', 'image', 'definition'].includes(node.type) && !/^(?:[a-z][a-z\d+.-]*:|#|\/)/i.test(node.url)) {
      const start = node.position.start.offset;
      const source = body.slice(start, node.position.end.offset);
      const marker = node.type === 'definition' ? ']:' : '](';
      const offset = source.indexOf(node.url, source.lastIndexOf(marker) + marker.length);
      const url = new URL(node.url, new URL(pagePath, 'https://wiki.example'));
      edits.push({ start: start + offset, end: start + offset + node.url.length, value: url.pathname + url.search + url.hash });
    }
    for (const child of node.children ?? []) visit(child);
  }
  visit(markdownToMdast(body, { position: true }));
  for (const edit of edits.sort((a, b) => b.start - a.start)) {
    body = body.slice(0, edit.start) + edit.value + body.slice(edit.end);
  }
  return body;
}
