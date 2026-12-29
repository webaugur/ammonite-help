# ammonite-help

A macOS-Help-style **search box for any application's menus, actions, controls and documentation** on
GNOME 50 - type "save as", see *File → Save As…*, press Enter to run it or **Tab/→ to be shown where it
is** (the menu opens and a blue arrow points at it).

* Zero changes to GNOME, GTK or Mutter. Pure session-bus + accessibility-bus + one Shell extension.
* **Standalone**: no dependency on ammonite-shell or ammonite-desktop. Runtime needs only `python3`, `python3-gi` and, for
  the widget provider, `gir1.2-atspi-2.0` (no pip packages).
* Core = **org.gtk.Menus / org.gtk.Actions** (names, hierarchy, accelerators, enablement, state, activation) merged
  with **AT-SPI2** (live widgets, exact bounds, "press the parent menu so the target appears").

## Layout

    ammonite_help/
      model.py          WindowContext, HelpItem (JSON-serialisable)
      coords.py         Wayland window-relative -> screen coordinate translation
      ranking.py        fuzzy ranking
      context.py        pid/app-id -> GApplication bus name + object paths (CLI fallback for the extension)
      providers/
        base.py         HelpProvider ABC, ProviderRegistry (merge, dedupe, rank, dispatch)
        gtk_dbus.py     org.gtk.Menus (Start/End, sections, submenus) + org.gtk.Actions (DescribeAll/Activate)
        atspi.py        bounded AT-SPI2 tree walk, reveal() opens collapsed menus, activate() does the action
        docs.py         documentation sources: .desktop, Yelp topics, man pages (whatis/apropos), local md/txt
      service.py        com.webaugur.AmmoniteHelp on the session bus
      cli.py            ammonite-help serve | query | activate | reveal | toggle | status
    bin/ammonite-help   launcher (works from a checkout)
    extensions/ammonite-help@webaugur.com/   GNOME Shell 50 ESM extension (HUD + pointer arrow)
    data/               D-Bus activation file template
    tests/              pytest + private-bus end-to-end tests

## D-Bus API (`com.webaugur.AmmoniteHelp`, `/com/webaugur/AmmoniteHelp`)

| method | in | out |
|---|---|---|
| `Query(s context_json, s query)` | window context, search text | JSON array of items (best first) |
| `Reveal(s item_id, s context_json)` | | `{ok, rect:{x,y,width,height} (screen coords), via, translated}` - opens parent menus if needed |
| `Activate(s item_id, s context_json)` | | `{ok, via, error?}` |
| `GetStatus()` | | providers, AT-SPI2 status, diagnostics |

`context_json` is a WindowContext: `pid, app_id, wm_class, title, frame_rect, buffer_rect, gtk_bus_name, gtk_app_path, gtk_window_path, gtk_menubar_path, gtk_app_menu_path`
(all obtainable from `Meta.Window`). Missing gtk_* fields are discovered from `pid`/`app_id`. An optional `limit` key caps results.

The Shell extension itself owns `com.webaugur.AmmoniteHelp.Shell` (`Toggle/Show/Hide`) so `ammonite-help toggle` works from a terminal or a launcher.

## Using it

    bin/ammonite-help status
    bin/ammonite-help query --pid $(pgrep -n nautilus) "new folder"
    bin/ammonite-help query --app org.gnome.Nautilus --json copy
    bin/ammonite-help query --bus-name org.example.App --app-path /org/example/App \
        --window-path /org/example/App/window/1 --menubar-path /org/example/App/menus/menubar "save"
    bin/ammonite-help activate --app org.example.App --window-path ... 'gtk:File → Save As…'
    bin/ammonite-help serve            # the session service the HUD talks to

Item flags in the table output: `A` = can activate, `P` = can point (has/gets bounds).

### HUD keys

Type to search. ↑/↓ select (and the arrow follows the selection when the item can be located), **Enter** runs it,
**Tab or →** closes the HUD and leaves the arrow/ring until you click, press a key, change window, or
`pointer-timeout` seconds pass, **Esc** closes. Default shortcuts `<Super>slash`, `Menu` (the Dell context-menu key) and `Help` (the Sun Type 6 Help key) (gsettings key `toggle-shortcut`,
schema `org.gnome.shell.extensions.ammonite-help`); optional top-bar **?** button (`show-panel-button`).

### Installing the extension and service (not done by the build)

Nothing in this repo touches ~/.config or ~/.local, enables the extension, or changes accessibility settings.
To try it (system/desktop configuration, so hand this to Indiana):

    ln -s "$PWD/extensions/ammonite-help@webaugur.com" ~/.local/share/gnome-shell/extensions/
    mkdir -p ~/.local/share/dbus-1/services
    sed "s|@BIN@|$PWD/bin/ammonite-help|" data/com.webaugur.AmmoniteHelp.service.in \
        > ~/.local/share/dbus-1/services/com.webaugur.AmmoniteHelp.service
    gnome-extensions enable ammonite-help@webaugur.com      # after re-login on Wayland

(The D-Bus service file lets the HUD start the service on demand; otherwise run `ammonite-help serve`.)

## How matching works

1. Every provider returns items for the window (`discover`); `search` may add query-dependent extras (apropos).
2. `merge_items` folds items with the same normalised breadcrumb across providers: the GTK item keeps its identity and
   action, AT-SPI contributes bounds and `can_point`; `sources` remembers each provider's own id.
3. `ranking.rank` scores title/breadcrumb/description tokens (exact > prefix > word-prefix > substring > fuzzy subsequence).
4. `activate` tries providers in order gtk → atspi → docs; `reveal` asks atspi first, then converts window-relative
   coordinates to screen space (`coords.to_screen`, using Mutter's buffer/frame rect).

## Adding a provider

    from ammonite_help.providers.base import HelpProvider
    from ammonite_help.model import HelpItem

    class MyProvider(HelpProvider):
        name = "mine"
        def discover(self, ctx):                       # list[HelpItem] for ctx's window
            return [HelpItem(id="mine:1", title="Do thing", breadcrumb="Mine → Do thing",
                             kind="action", provider="mine", can_activate=True)]
        def activate(self, item_id, ctx):              # -> {"ok": bool, "error"?: str}
            return {"ok": True}
        # optional: search(ctx, query), reveal(item_id, ctx) -> (x, y, w, h) in self.coords_space, available()

Register it in `providers/__init__.py:default_registry()` (or `registry.register(MyProvider())`). Keep ids stable
across calls: the service is stateless between D-Bus requests (results are cached ~3 s in the registry).

## Adding documentation

`providers/docs.py` already separates *sources* from the provider. Subclass `DocSource`, return `DocTopic`s
(title, description, `open_argv`), and add it to `DocsProvider(sources=[...])`. Built in: .desktop comment ("About X"),
Yelp topics from /usr/share/help (`X-GNOME-DocPath` or exe name; opens `yelp help:...`), man pages via
whatis for the app executable plus apropos for queries ≥ 3 characters (opens `yelp man:...`), and any Markdown/text under
`$AMMONITE_HELP_DOCS` (colon separated directories; opens with xdg-open) - the hook for project docs, doclog or manuals.

## Tests

    python3 -m pytest -q                         # everything below
    make e2e                                     # just the two end-to-end runs, verbose

* unit: menu-tree parsing, action merge/state, ranking, registry merge/dispatch/failure isolation, coordinate
  translation, AT-SPI walk limits and reveal (fake trees), docs discovery, JS parse (gjs + node), schema
  `glib-compile-schemas --strict`, gjs unit tests of the extension's pure logic (`tests/js/util_test.js`).
* `tests/e2e_private_bus.py` - a mock GApplication exports menus/actions with GIO's *real* exporters on a private
  `dbus-run-session` bus; the CLI and the session service query it, activate actions (including string/int
  targets) and verify the app received them.
* `tests/e2e_atspi_xvfb.py` - real AT-SPI2 against a GTK3 app inside a private Xvfb + private bus.
* Both end-to-end scripts also require GSETTINGS_BACKEND=memory: at-spi-bus-launcher mirrors org.a11y.Status.IsEnabled into the real
  dconf key toolkit-accessibility, so without the in-memory backend a test run flips it on the live desktop (it happened once while
  building this; reverted).
* Both end-to-end scripts refuse to run unless `AMMONITE_HELP_E2E=1` (and the Xvfb one refuses under Wayland) so they can never poke
  at the live desktop.

## Known limits / next steps

* The Shell extension is syntax-checked and its logic unit-tested, but it has not been run inside a live GNOME Shell 50
  session (the build deliberately never enables it).
* GTK4 header-bar popovers (hamburger menus) are not in the AT-SPI tree until opened; they are only found if the app
  also exports them via org.gtk.Menus. A "probe by opening menu buttons" pass is the planned next step.
* AT-SPI2 only has data if the app publishes its tree. On GNOME toolkits that happens once an accessibility client
  enables `org.a11y.Status.IsEnabled` (or `toolkit-accessibility` is on). The GTK provider works without it.
* Window-relative → screen translation is heuristic when a window sits at (0, 0) of its monitor (both readings coincide).

## doclog results

If ammonite-doclog is installed, queries of three or more characters also list up to five doclog results below the others. Without it the doclog provider reports unavailable.
