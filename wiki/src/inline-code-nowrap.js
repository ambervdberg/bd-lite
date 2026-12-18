const name = (part) => part !== undefined && !/^(\s+|\/)$/.test(part);

export default {
  name: 'inline-code-nowrap',
  element: {
    filter: ['code'],
    visit(node, ctx) {
      for (let parent = ctx.parent(node); parent; parent = ctx.parent(parent)) {
        if (parent.tagName === 'pre') return;
      }
      ctx.setProperty(node, 'children', node.children.flatMap((child) => {
        if (child.type !== 'text') return [child];
        // Paths and lists wrap between names only. A browser finds no break after "/" or "," by itself, so <wbr> marks one.
        const parts = child.value.split(/(\s+|[/,])/).filter(Boolean);
        return parts.flatMap((value, i) => {
          const text = { type: 'text', value };
          if ((value === '/' || value === ',') && name(parts[i - 1]) && name(parts[i + 1])) {
            return [text, { type: 'element', tagName: 'wbr', properties: {}, children: [] }];
          }
          return value.includes('-') && value.length <= 24
            ? { type: 'element', tagName: 'span', properties: { className: ['nowrap'] }, children: [text] }
            : text;
        });
      }));
    },
  },
};
