import { getCollection } from 'astro:content';
import type { APIRoute, GetStaticPaths } from 'astro';
import { resolveMarkdownLinks } from '../markdown-links.js';

// Agents read pages as Markdown without the site layout.
export const getStaticPaths = (async () => {
  const docs = await getCollection('docs');
  return docs.map((entry) => ({
    params: { slug: entry.id || 'index' },
    // An MDX page starts with component imports, which are no Markdown.
    props: {
      title: entry.data.title,
      body: resolveMarkdownLinks(
        entry.body?.replace(/^import .+\n+/gm, '') ?? '',
        `${import.meta.env.BASE_URL.replace(/\/$/, '')}/${!entry.id || entry.id === 'index' ? '' : `${entry.id}/`}`,
      ),
    },
  }));
}) satisfies GetStaticPaths;

export const GET: APIRoute = ({ props }) =>
  new Response(`# ${props.title}\n\n${props.body ?? ''}`, {
    headers: { 'Content-Type': 'text/markdown; charset=utf-8' },
  });
