---
name: sunset-ui
description: Building screens with the Sunset UI kit - read its bundled rules, use only kit components, never restyle them. Use for any frontend/UI task.
---

# Sunset UI (short form)

- Read first: the package's root `llms.txt`, `agents/rules.md`, and `agents/components/<name>.md` for each component you use (`python factory/core/cli.py ui-rules` prints the paths).
- App root: `<SunsetProvider theme="light">`; import `<scope>/sunset-ui/styles.css` and `base.css` once; never import `themes/`.
- Sealed components: no `className`, `style`, `asChild`, `render` on kit components (only HoverCardTrigger, ContextMenuTrigger, InputGroupButton take `asChild`). No CSS on kit internals. Never set `--sunset-*` / `--sn-*`.
- Layout: Page, PageHeader, Section, Grid/GridItem, Stack (or your own wrapper elements). Dialog for create/edit forms, Sheet for row detail/filters. Icons: Phosphor.
- The kit comes from the private registry already configured; never install the unscoped public `sunset-ui`.
- Check: `python factory/core/cli.py ui-guard` must exit 0.
