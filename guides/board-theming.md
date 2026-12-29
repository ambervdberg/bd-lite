# Board theming

You change the look of the board by setting CSS tokens in one file of your own. To see a change, you only have to reload the board. The server does not need a build or a restart.

## Your own CSS

1. Create `board-custom.css` in the server folder. That is `~/.bd-lite/server` by default, or the folder you set in `BD_LITE_HOME`.

```css
:root {
  --accent: light-dark(#0a5bd8, #7cb8ff);
  --bg: light-dark(#ffffff, #0b0b0b);
  --radius-card: 4px;
  --font: Georgia, serif;
}
```

2. Reload the board. The change is there.

The [token table](#tokens) lists each name you can set.

Notes:

- The server reads the file on each request and puts it after its own CSS, so your `:root` rule wins in both themes.
- The file is outside the installed package, so `uv tool upgrade bd-lite` leaves it alone.
- It is not part of the nightly [backup](/bd-lite/guides/backup/), so keep your own copy.
- Set tokens only. Other selectors work today, but classes and ids can change in any release.
- If the server cannot read the file, for example because it is not UTF-8, the board loads without it. The server log gets one line that starts with `board-custom.css skipped`.

## Examples

Copy one of these `board-custom.css` files and change the values.

### Teal and square

This sets a teal accent, also for the human chip and the drop marker, and removes the rounded corners.

```css
:root {
  --accent: light-dark(#24837B, #3AA99F);
  --need: light-dark(#24837B, #3AA99F);
  --drop: light-dark(#24837B, #3AA99F);
  --radius-card: 0;
  --radius: 0;
}
```

<figure class="board-figure">
<a href="../../images/theme-teal-square-board-wide-light.png" class="board-shot board-shot-light" target="_blank" rel="noopener"><picture><source media="(max-width: 56rem)" srcset="../../images/theme-teal-square-board-phone-light.png" /><img src="../../images/theme-teal-square-board-wide-light.png" alt="The board with the teal and square theme" loading="lazy" /></picture></a>
<a href="../../images/theme-teal-square-board-wide-dark.png" class="board-shot board-shot-dark" target="_blank" rel="noopener"><picture><source media="(max-width: 56rem)" srcset="../../images/theme-teal-square-board-phone-dark.png" /><img src="../../images/theme-teal-square-board-wide-dark.png" alt="The board with the teal and square theme" loading="lazy" /></picture></a>
<figcaption>The board with this file.</figcaption>
</figure>

<figure class="board-figure">
<a href="../../images/theme-teal-square-item-wide-light.png" class="board-shot board-shot-light" target="_blank" rel="noopener"><picture><source media="(max-width: 56rem)" srcset="../../images/theme-teal-square-item-phone-light.png" /><img src="../../images/theme-teal-square-item-wide-light.png" alt="An open item with an image and a Markdown file attached, in the teal and square theme" loading="lazy" /></picture></a>
<a href="../../images/theme-teal-square-item-wide-dark.png" class="board-shot board-shot-dark" target="_blank" rel="noopener"><picture><source media="(max-width: 56rem)" srcset="../../images/theme-teal-square-item-phone-dark.png" /><img src="../../images/theme-teal-square-item-wide-dark.png" alt="An open item with an image and a Markdown file attached, in the teal and square theme" loading="lazy" /></picture></a>
<figcaption>An open item with attachments.</figcaption>
</figure>

### Serif paper

This sets a serif font and softer card corners. In light you get a warm paper page with white cards, and in dark a warm dark page.

```css
:root {
  --font: Georgia, "Times New Roman", serif;
  --bg: light-dark(#FAF7EE, #14120F);
  --card: light-dark(#FFFFFF, #1F1C18);
  --radius-card: 10px;
}
```

<figure class="board-figure">
<a href="../../images/theme-serif-paper-board-wide-light.png" class="board-shot board-shot-light" target="_blank" rel="noopener"><picture><source media="(max-width: 56rem)" srcset="../../images/theme-serif-paper-board-phone-light.png" /><img src="../../images/theme-serif-paper-board-wide-light.png" alt="The board with the serif paper theme" loading="lazy" /></picture></a>
<a href="../../images/theme-serif-paper-board-wide-dark.png" class="board-shot board-shot-dark" target="_blank" rel="noopener"><picture><source media="(max-width: 56rem)" srcset="../../images/theme-serif-paper-board-phone-dark.png" /><img src="../../images/theme-serif-paper-board-wide-dark.png" alt="The board with the serif paper theme" loading="lazy" /></picture></a>
<figcaption>The board with this file.</figcaption>
</figure>

<figure class="board-figure">
<a href="../../images/theme-serif-paper-item-wide-light.png" class="board-shot board-shot-light" target="_blank" rel="noopener"><picture><source media="(max-width: 56rem)" srcset="../../images/theme-serif-paper-item-phone-light.png" /><img src="../../images/theme-serif-paper-item-wide-light.png" alt="An open item with an image and a Markdown file attached, in the serif paper theme" loading="lazy" /></picture></a>
<a href="../../images/theme-serif-paper-item-wide-dark.png" class="board-shot board-shot-dark" target="_blank" rel="noopener"><picture><source media="(max-width: 56rem)" srcset="../../images/theme-serif-paper-item-phone-dark.png" /><img src="../../images/theme-serif-paper-item-wide-dark.png" alt="An open item with an image and a Markdown file attached, in the serif paper theme" loading="lazy" /></picture></a>
<figcaption>An open item with attachments.</figcaption>
</figure>

## How themes work

All colours are CSS custom properties on `:root`. The value of a colour token is `light-dark(<light>, <dark>)`, so one value covers both themes. Use the same form in your own file, as `--accent` does above.

The board follows the light or dark setting of your system. Two things can override that:

- Add `?theme=light` or `?theme=dark` to the board address, for example `http://127.0.0.1:8790/board?theme=dark`. It only works for that page load.
- A page that frames the board can post a message to the framed board window:

```js
{type: "bd-lite-theme", theme: "light" | "dark"}
```

The board takes that message only from an origin listed in `BD_LITE_FRAME_ANCESTORS` and ignores all others. [Service files](/bd-lite/reference/admin-commands/#service-files) says how to set that variable.

Both overrides only set `color-scheme`, which picks the side of each `light-dark()`.

## Tokens

The defaults use the Flexoki palette. The board loads no external styles or fonts. Primary actions and the filled column bars follow `--accent`, which is blue by default.

| Token | Role | Light | Dark |
| --- | --- | --- | --- |
| `--bg` | Page background | `#F2F0E5` | `#100F0F` |
| `--surface` | Header and field fill | `#FFFCF0` | `#1C1B1A` |
| `--card` | Item card fill | `#FFFCF0` | `#282726` |
| `--ink` | Main text | `#1C1B1A` | `#EDECE6` |
| `--muted` | Secondary text | `#575653` | `#9F9D96` |
| `--faint` | Hints and placeholders | `#878580` | `#6F6E69` |
| `--line` | Card edges and dividers | `color-mix(in oklab,#100F0F 8%,transparent)` | `color-mix(in oklab,#FFFCF0 9%,transparent)` |
| `--accent` | Primary actions and blue accent | `#205EA6` | `#205EA6` |
| `--soft` | Code and quiet inset fill | `#E6E4D9` | `#282726` |
| `--danger` | Error text | `#AF3029` | `#E8705F` |
| `--danger-soft` | Error fill | `color-mix(in oklab,var(--danger) 14%,var(--surface))` | `color-mix(in oklab,var(--danger) 14%,var(--surface))` |
| `--warn` | Warning state colour | `#BC5215` | `#DA702C` |
| `--warn-soft` | Warning fill | `color-mix(in oklab,var(--warn) 14%,var(--surface))` | `color-mix(in oklab,var(--warn) 14%,var(--surface))` |
| `--need` | Human chip fill | `#205EA6` | `#205EA6` |
| `--need-ink` | Human chip text | `#FFFCF0` | `#FFFCF0` |
| `--drop` | Drop marker | `#205EA6` | `#66A0C8` |
| `--signal-bg` | Signal chip fill | `#DAD8CE` | `#343331` |
| `--signal-ink` | Signal chip text | `#1C1B1A` | `#EDECE6` |
| `--backdrop` | Scrim behind the create panel | `color-mix(in oklab,#100F0F 35%,transparent)` | `color-mix(in oklab,#100F0F 55%,transparent)` |
| `--font` | Interface font family | `ui-rounded,"SF Pro Rounded",Nunito,"Varela Round","Segoe UI","Noto Sans",system-ui,sans-serif` | same |
| `--font-mono` | Code font family | `ui-monospace,SFMono-Regular,Consolas,monospace` | same |
| `--radius` | Field and button corners | `var(--radius-s)` | same |
| `--radius-card` | Item card corners | `var(--radius-m)` | same |
| `--shadow` | Panel and drag shadow | `0 1px 2px color-mix(in oklab,#100F0F 7%,transparent)` | `0 1px 2px transparent` |
| `--surface-sunk` | Lane, rendered text and disabled control fill | `#E6E4D9` | `#1C1B1A` |
| `--surface-raised` | Dialog and save bar fill | `#FFFCF0` | `#282726` |
| `--line-strong` | Hover and empty state edge | `#878580` | `#575653` |
| `--space-1` | Spacing step 1 | `4px` | same |
| `--space-2` | Spacing step 2 | `8px` | same |
| `--space-3` | Spacing step 3 | `12px` | same |
| `--space-4` | Spacing step 4 | `16px` | same |
| `--space-5` | Spacing step 5 | `24px` | same |
| `--space-6` | Spacing step 6 | `40px` | same |
| `--text-xs` | Labels and chips | `12px` | same |
| `--text-s` | Hints and buttons | `13px` | same |
| `--text-m` | Body text | `14px` | same |
| `--text-lead` | Reading text and small heads | `16px` | same |
| `--text-head` | Dialog and markdown heads | `18px` | same |
| `--text-l` | Page and open item heads | `24px` | same |
| `--weight-regular` | Regular type weight | `400` | same |
| `--weight-strong` | Strong type weight | `600` | same |
| `--weight-bold` | Bold type weight | `700` | same |
| `--z-raised` | Sticky content within a panel | `1` | same |
| `--z-sticky` | Phone column switcher | `10` | same |
| `--z-overlay` | Scrim, open item and create panel | `20` | same |
| `--z-popover` | Dragged card and drop marker | `30` | same |
| `--motion` | Transition duration | `200ms` | same |
| `--control-h` | Control height before touch overrides | `40px` | same |
| `--radius-s` | Small control corners | `10px` | same |
| `--radius-m` | Card and dialog corners | `14px` | same |
| `--radius-pill` | Chip corners | `999px` | same |
| `--quiet-fill` | Quiet button fill | `#C6DDE8` | `#133051` |
| `--quiet-fill-hover` | Quiet button hover fill | `#ABCFE2` | `#163B66` |
| `--quiet-ink` | Quiet button text | `#403E3C` | `#CECDC3` |
| `--fx-black` | Priority chip text | `#100F0F` | `#100F0F` |
| `--fx-paper` | Text on primary actions and bands | `#FFFCF0` | `#FFFCF0` |
| `--fx-500` | Field edge with control contrast | `#878580` | `#878580` |
| `--fx-red-300` | P0 chip fill | `#E8705F` | `#E8705F` |
| `--fx-orange-300` | P1 chip fill | `#EC8B49` | `#EC8B49` |
| `--fx-red-600` | Bug chip fill | `#AF3029` | `#AF3029` |
| `--fx-purple-600` | Epic and feature chip fill | `#5E409D` | `#5E409D` |
| `--chip-quiet` | Quiet status and label chip fill | `#DAD8CE` | `#343331` |
| `--attention` | Information state colour | `#205EA6` | `#4385BE` |
| `--attention-soft` | Information fill | `color-mix(in oklab,var(--attention) 14%,var(--surface))` | `color-mix(in oklab,var(--attention) 14%,var(--surface))` |
| `--warn-text` | Readable warning text | `#9D4310` | `#EC8B49` |
| `--font-num` | Ids and tabular numbers | `ui-monospace,"SF Mono","Cascadia Mono","JetBrains Mono","DejaVu Sans Mono",monospace` | same |
| `--focus-ring` | Control focus ring from the accent | `oklch(from var(--accent) clamp(0,l,.55) c h)` | `oklch(from var(--accent) clamp(.7,l,1) c h)` |
| `--band-fill` | Column bar and item band fill | `color-mix(in srgb,var(--accent) 75%,var(--fx-black))` | `color-mix(in oklab,var(--accent) 74%,var(--fx-black))` |

The board works out `--focus-ring` from `--accent`, and it stays readable when you change the accent. Its lightness is at most 0.55 in light and at least 0.7 in dark.

## What you can count on

Token names follow semver. A new token is a minor change. A renamed or removed token is a major change and gets a changelog line. Selectors, classes and ids can change in any release.

A test in the repo keeps the table above equal to the `:root` block of `board.css`, so the list is complete.

Keep this in mind when you restyle:

- Below 720px the board shows one column at a time with a column switcher. Above that, the lanes scroll sideways when they do not fit.
- From 901px the open item gets a sticky side column.
- On narrow screens and touch devices, controls are at least 44px high.
- When your system has reduced motion on, `--motion` becomes `0ms`.