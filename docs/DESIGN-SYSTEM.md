# Aukhenz design system in Dental OS

Dental OS now uses the Aukhenz design system, the one look shared by every Aukhenz product (HealthOS, Dental OS, BusinessOS, Rampart, Magnetar, Aukhenz AI and Trading Intelligence). The source of truth is the Figma file "Aukhenz Design System" (Foundations, Components and Screens pages).

## What changed

- `dental_os/static/app.css`: the colour variables (`--bg`, `--card`, `--ink`, `--muted`, `--line`, `--brand` and the status colours) now hold Aukhenz values, light and dark. The names did not change, so every page picks them up. New variables: `--line-soft`, `--brand-hover`, the menu colours (`--nav*`), `--accent` (the Health division teal), the fonts, two shadows and a focus ring.
- Fonts: Manrope for headings and big numbers, Inter for everything people read and type, JetBrains Mono for code and data. They are served from `dental_os/static/fonts/` (latin and latin-ext, which covers French accents, Ghanaian letters such as ɛ and ɔ, and the cedi sign ₵). Nothing is loaded from Google or any other site, so the Content Security Policy is unchanged, the app keeps working offline, and no visitor's address goes to a font service. All three are SIL Open Font License; the licences are next to the files.
- The menu is dark (Aukhenz navy). On screens 1,200 pixels and wider it becomes a 264 pixel sidebar on the start side (left, or right in Arabic) with the groups listed underneath each other. Narrower screens keep the top menu, and phones keep the menu button.
- Cards, buttons, inputs, tables and messages follow the component specs: 12 pixel card corners with a light shadow, a brand focus ring on fields, a darker primary button on hover, a coloured edge on messages.
- `base.html` and `manifest.webmanifest`: the browser theme colour is the Aukhenz navy `#131842`.

## Rules for new screens

- Use the variables, never a hex colour, so light and dark both work. `tests.test_v58` checks the text pairs for WCAG AA contrast in both themes.
- Use logical properties only (`margin-inline-start`, not `margin-left`), as `tests.test_v66` requires, so Arabic reads right to left.
- Primary button for the one main action on a page. Danger only for actions that remove or write off something.
- Numbers in tables get `class="num"` so the digits line up.

## Not done yet

- Shared components as Jinja macros (stat card, card header, badge, empty state), so templates stop repeating markup.
- The Dental OS icon (`icon.svg`) is unchanged; the Aukhenz star mark shows next to the clinic name in the menu.
- Charts still use the colours they had.
