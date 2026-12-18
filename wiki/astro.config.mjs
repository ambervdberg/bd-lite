import { existsSync, readFileSync, writeFileSync } from 'node:fs';
import { satteri } from '@astrojs/markdown-satteri';
import { defineConfig } from 'astro/config';
import starlight from '@astrojs/starlight';
import starlightLlmsTxt from 'starlight-llms-txt';
import inlineCodeNowrap from './src/inline-code-nowrap.js';

const base = process.env.WIKI_BASE || '/';
const site = process.env.WIKI_SITE || 'http://localhost:4321';

const sidebar = JSON.parse(readFileSync(new URL('./sidebar.json', import.meta.url), 'utf8'));

// llms.txt lists each sidebar page with its description, so a new page shows up with no extra config.
function llmsPageList() {
  const root = new URL(base.endsWith('/') ? base : `${base}/`, site);
  return sidebar
    .flatMap((entry) => entry.items ?? [entry])
    .map(({ label, slug }) => {
      const md = new URL(`./src/content/docs/${slug}.md`, import.meta.url);
      const page = readFileSync(existsSync(md) ? md : new URL(`./src/content/docs/${slug}.mdx`, import.meta.url), 'utf8');
      const description = page.match(/^description: *(.+)$/m)?.[1] ?? '';
      return `- [${label}](${new URL(`./${slug}.md`, root)}): ${description}`;
    })
    .join('\n');
}

export default defineConfig({
  site,
  base,
  markdown: { processor: satteri({ hastPlugins: [inlineCodeNowrap] }) },
  integrations: [
    starlight({
      title: 'bd-lite',
      social: [{ icon: 'github', label: 'GitHub', href: 'https://github.com/ambervdberg/bd-lite' }],
      favicon: '/favicon.svg',
      plugins: [starlightLlmsTxt({ details: ['Each page as raw Markdown.', llmsPageList()].join('\n\n') })],
      // Runs in the head, before Starlight's TOC makes its observer.
      head: [{ tag: 'script', content: readFileSync(new URL('./src/frame-observer-root.js', import.meta.url), 'utf8') }],
      customCss: ['./src/styles/theme.css'],
      expressiveCode: { defaultProps: { wrap: true, preserveIndent: true, hangingIndent: 2 } },
      // Framed in the dashboard, theme.css and ThemeSelect drop the stock title, social icon and theme parts.
      components: {
        MobileMenuToggle: './src/components/MobileMenuToggle.astro',
        Sidebar: './src/components/Sidebar.astro',
        ThemeProvider: './src/components/ThemeProvider.astro',
        ThemeSelect: './src/components/ThemeSelect.astro',
      },
      sidebar,
    }),
    {
      name: 'relative-llms-links',
      hooks: {
        'astro:build:done': ({ dir }) => {
          if (process.env.WIKI_SITE) return;
          const file = new URL('llms.txt', dir);
          const root = new URL(base.endsWith('/') ? base : `${base}/`, site).href;
          writeFileSync(file, readFileSync(file, 'utf8').replaceAll(root, './'));
        },
      },
    },
  ],
});
