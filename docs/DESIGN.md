# PeakCut design system

How PeakCut looks and behaves. Read this before changing anything in `web/`.

The aim: calm, clear and precise, in the manner of Apple's own apps. The video and the clips are the colourful
thing on screen; the interface around them stays neutral.

Pages are plain HTML, CSS and JavaScript with no build step, so each page carries its own styles. The app
(`web/index.html`) is the reference: tokens at the top of its `<style>`, motion and finish in the
**finish layer** at the end. The other pages (`landing`, `auth`, `reset`, `legal`, `admin`) each end with a short
finish layer of the same rules. A change to a shared rule has to be made on every page that uses it.

## 1. Principles

1. **One accent.** Blue marks what you can press or have chosen. Everything else is black, white and grey.
2. **Fill, not outline.** Buttons, notices and empty places are soft grey fills. A line is for separating, never
   for decorating: no coloured side stripes, no dashed boxes (the one exception: a drop target while dragging).
3. **Depth says "on top".** Shadows belong to things that float (dialogs, menus, toasts) or lift on hover.
4. **Everything you touch answers**: hover, press and focus all show.
5. **Motion explains, briefly.** It shows where something came from. Only the logo loops for decoration.

## 2. Type

| Use | Size / weight |
|---|---|
| Landing headline | 40–68px, 700, letter spacing -0.04em |
| Landing section heading | 30–48px, 700, -0.035em |
| Page title | 20px, 650 |
| Section heading | 17–26px, 650–700, -0.022em |
| Body | 14px in the app, 16px on public pages |
| Secondary | 12–13px, `--dim` |
| Smallest | 11px. Nothing smaller for new work |

- Font: `--sans` is `-apple-system, BlinkMacSystemFont, "Inter", "Segoe UI", system-ui, sans-serif`: San
  Francisco on Apple devices, Inter (Google Fonts, with optical sizing) elsewhere.
- Numbers that change or line up (timecodes, counts, money) use `font-variant-numeric: tabular-nums`.
- Code and commands use `--code`.
- Archivo Black, Anton and Poppins are loaded only to preview caption styles. Do not use them in the interface.
- Sentence case everywhere. Buttons say what they do: "Make clips", not "Submit".

## 3. Colour

Always use the variables, never a hex code, so themes and the person's own accent keep working.

| Variable | Light | Use |
|---|---|---|
| `--bg` | `#FFFFFF` | page |
| `--muted` | `#F5F5F7` | buttons, sidebar, notices |
| `--hover` | `#E8E8ED` | hover on a grey fill, chosen row |
| `--raised` | `#FFFFFF` | a piece that sits on grey (dark: `#3A3A3C`) |
| `--line`, `--line-2`, `--line-3` | `#EBEBEF`, `#DEDEE3`, `#C7C7CC` | separators, field edges |
| `--text`, `--dim`, `--faint` | `#1D1D1F`, `#6E6E73`, `#86868B` | text, secondary, hints |
| `--brand` | `#0071E3` | accent; text on it is `--on-brand` |
| `--good`, `--bad`, `--warn`, `--live` | green, red, amber, red | meaning only, never decoration |
| `--frame*` | near black | behind video, toasts, floating bars |

- Light themes: Light, Chalk, Mist, Rose, Sage, Sand, Lavender. Dark: Dark, Graphite, Midnight, Black, Forest,
  Plum, Ocean. Ids are the names in lower case, except Light (`paper`) and Dark (`ember`). They are saved in
  people's browsers, so do not rename an id.
- A new theme: add its id to `LOOK_THEMES` and `LOOK_NAMES` and one `[data-theme=…]` line that sets every surface,
  line and text variable. `--dim` needs 4.5:1 on both `--bg` and `--muted`.
- The accent can be changed in Settings, Appearance. Text on an accent fill is `--on-brand`, never a fixed colour.
- The public pages are light only and use the same values written out.

## The logo

"Chirag" means lamp: a **C that holds a flame**, on a rounded tile with a two-colour gradient, beside the name in
matching round strokes (drawn as SVG, no font).

- In the app it is inline in `index.html`: the gradient runs from `--brand` to the same colour turned 50° in hue,
  the colours drift slowly, the flame flickers on hover, and the tab icon is redrawn to match.
- Elsewhere it is `web/brand/logo.svg` (dark name), `logo-light.svg` (white name) and `favicon.svg`; their colours
  flow through blue, violet and teal. `peakcut.ico` and `logo-email.png` are still pictures of the same mark.
- `/brand/` files are kept by browsers for a week: when the art changes, raise the `?v=` on the pages that use it.

## 4. Shape and depth

- Radius: `--r-sm` 6px (tags), `--r` 10px (buttons, fields), `--r-lg` 14px (cards, notices), `--r-xl` 20px
  (dialogs, the link box). Public pages: pill buttons (980px), 22px cards.
- Shadows: `--shadow-1` resting raised pieces, `--shadow-2` hover lift and toasts, `--shadow-3` dialogs and menus.
- Bars that stay put while content scrolls are solid in the app (live blur costs frames while scrolling).
- Spacing steps: 4, 8, 12, 16, 24, 32, 48, 64.

## 5. Motion

| Token | Value | Use |
|---|---|---|
| `--ease` | `cubic-bezier(.2,.8,.2,1)` | almost everything |
| `--spring` | `cubic-bezier(.34,1.3,.5,1)` | dialogs, menus, toasts, switches (a slight overshoot) |

| Moment | What happens | Time |
|---|---|---|
| Hover | fill changes; primary buttons gain a soft blue glow | 180ms |
| Press | scales to .97 (icons .9, rows .985) | 180ms |
| Hover on a clip or card | lifts 2–4px with a shadow; its picture zooms 1.04 inside the frame | 220–250ms |
| Focus in a field | a soft 4px accent ring (`--ring`) | 180ms |
| Moving between pages | the new page fades in and rises 4px (`go()` in `index.html`) | 120ms |
| Dialog opens / closes | rises and grows from 96% / sinks back; the page behind dims (no blur) | 120–140ms |
| Menu or popover | grows from its corner | 100–140ms |
| Toast | springs in, fades out | 280ms / 200ms |

- The one thing that moves by itself is the logo's colour (and live or working dots).
- A redraw of the same page must not animate (the page redraws itself while clips are made).
- Animate `transform`, `opacity`, colour and shadow. Not width, height or position.
- Every page turns motion off for `prefers-reduced-motion`, pseudo-elements and `::backdrop` included. An
  animation started from JavaScript has to check it itself.

## 6. Components

- **Buttons** `.btn`: grey fill. `.primary` blue, one per area. `.ghost` no fill. `.danger` soft red.
  `.dark` solid ink. Sizes `.sm` 30px, default 36px, `.lg` 44px. Disabled: faded, no hover.
- **Fields**: white, 1px `--line-2`, focus ring. Every field has a label.
- **Switch** `label.sw`, **segmented control** `.seg` (chosen part raised white), **tabs** `.tabbtn` (accent line).
- **Sidebar**: light grey (dark in dark themes), chosen item a rounded grey pill with an accent icon.
- **Notices** `.vb`, `.note`: soft fill with an icon. **Empty places** `.empty`: soft fill, one sentence, one button.
- **Dialogs**: the native `<dialog>` with `showModal()`, so Escape, focus and the backdrop work by themselves.

## 7. How the flows behave

- Moving between pages is instant to click and soft to arrive. The sidebar always shows where you are.
- A dialog closes by its button, by Escape, or by a click outside. A click outside does **not** close one that
  has something typed in it.
- Anything that cannot be undone asks first (`ask()`), with the dangerous button in red and named for the action.
- After an action, say what happened in a toast, in plain words. A problem toast offers Report.
- Waiting is always visible: a shimmer where content will be, a spinner or progress where work is running.

## 8. Accessibility

- Text contrast at least 4.5:1 for body text; `--faint` is for hints only.
- A visible focus outline on everything reachable by keyboard (`:focus-visible`).
- Icon-only buttons have `aria-label` and `title`.
- Colour is never the only sign: pair it with a word or an icon.
- Check at 390px wide: no sideways scrolling.
