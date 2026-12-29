// Ammonite Help: macOS-Help-style search HUD + pointer arrow for GNOME Shell 50.
// All the searching happens in the standalone ammonite-help session service
// (com.webaugur.AmmoniteHelp); this file only captures the focused window,
// shows results and draws the arrow.  No dependency on ammonite-shell.
// SPDX-License-Identifier: GPL-3.0-or-later

import Clutter from 'gi://Clutter';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import Meta from 'gi://Meta';
import Shell from 'gi://Shell';
import St from 'gi://St';

import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import * as PanelMenu from 'resource:///org/gnome/shell/ui/panelMenu.js';

import {
    buildContext, kindInfo, parseItems, wrapIndex, prettyAccel, ringRect, arrowPlacement,
    ensureActorVisibleInScrollView, isServiceUnavailable,
} from './util.js';

const SVC_NAME = 'com.webaugur.AmmoniteHelp';
const SVC_PATH = '/com/webaugur/AmmoniteHelp';
const SVC_IFACE = 'com.webaugur.AmmoniteHelp';

const SHELL_NAME = 'com.webaugur.AmmoniteHelp.Shell';
const SHELL_PATH = '/com/webaugur/AmmoniteHelp/Shell';
const SHELL_XML = '<node><interface name="com.webaugur.AmmoniteHelp.Shell">' +
    '<method name="Toggle"/><method name="Show"/><method name="Hide"/>' +
    '</interface></node>';

const ARROW_SIZE = {width: 36, height: 28};
const QUERY_DELAY_MS = 120;
const REVEAL_DELAY_MS = 180;

function callService(cancellable, method, signature, args, timeoutMs = 15000) {
    return new Promise((resolve, reject) => {
        Gio.DBus.session.call(
            SVC_NAME, SVC_PATH, SVC_IFACE, method,
            new GLib.Variant(signature, args),
            new GLib.VariantType('(s)'),
            Gio.DBusCallFlags.NONE, timeoutMs, cancellable,
            (conn, res) => {
                try {
                    resolve(conn.call_finish(res).deepUnpack()[0]);
                } catch (e) {
                    reject(e);
                }
            });
    });
}

// ---------------------------------------------------------------------------
// Pointer arrow + highlight ring, drawn on the Shell's uiGroup
// ---------------------------------------------------------------------------
class PointerOverlay {
    constructor() {
        this._ring = new St.Widget({style_class: 'ammonite-help-ring', visible: false, reactive: false});
        this._arrow = new St.DrawingArea({
            width: ARROW_SIZE.width, height: ARROW_SIZE.height, visible: false, reactive: false,
        });
        this._arrow.set_pivot_point(0.5, 0.5);
        this._repaintId = this._arrow.connect('repaint', area => this._paint(area));
        Main.layoutManager.uiGroup.add_child(this._ring);
        Main.layoutManager.uiGroup.add_child(this._arrow);
    }

    _paint(area) {
        const cr = area.get_context();
        const [w, h] = area.get_surface_size();
        cr.setSourceRGBA(0.384, 0.627, 0.918, 1.0);
        cr.moveTo(0, h * 0.3);
        cr.lineTo(w * 0.55, h * 0.3);
        cr.lineTo(w * 0.55, 0);
        cr.lineTo(w, h / 2);
        cr.lineTo(w * 0.55, h);
        cr.lineTo(w * 0.55, h * 0.7);
        cr.lineTo(0, h * 0.7);
        cr.closePath();
        cr.fillPreserve();
        cr.setSourceRGBA(1, 1, 1, 0.92);
        cr.setLineWidth(1.5);
        cr.stroke();
        cr.$dispose();
    }

    get visible() {
        return this._arrow.visible;
    }

    show(rect) {
        const cx = rect.x + rect.width / 2;
        const cy = rect.y + rect.height / 2;
        const monitor = Main.layoutManager.monitors.find(m =>
            cx >= m.x && cx < m.x + m.width && cy >= m.y && cy < m.y + m.height) ||
            Main.layoutManager.primaryMonitor;
        const ring = ringRect(rect);
        this._ring.set_position(ring.x, ring.y);
        this._ring.set_size(ring.width, ring.height);

        const p = arrowPlacement(rect, monitor, ARROW_SIZE);
        this._arrow.remove_all_transitions();
        this._ring.remove_all_transitions();
        this._arrow.set_position(Math.round(p.cx - ARROW_SIZE.width / 2), Math.round(p.cy - ARROW_SIZE.height / 2));
        this._arrow.rotation_angle_z = p.rotation;
        this._arrow.translation_x = 0;
        this._arrow.translation_y = 0;
        for (const a of [this._ring, this._arrow]) {
            a.opacity = 0;
            a.show();
            a.ease({opacity: 255, duration: 160, mode: Clutter.AnimationMode.EASE_OUT_QUAD});
        }
        this._arrow.queue_repaint();
        this._arrow.ease({
            translation_x: p.bob[0] * 9,
            translation_y: p.bob[1] * 9,
            duration: 480,
            mode: Clutter.AnimationMode.EASE_IN_OUT_QUAD,
            autoReverse: true,
            repeatCount: -1,
        });
        this._ring.ease({
            opacity: 150,
            duration: 700,
            delay: 200,
            mode: Clutter.AnimationMode.EASE_IN_OUT_QUAD,
            autoReverse: true,
            repeatCount: -1,
        });
    }

    hide() {
        for (const a of [this._ring, this._arrow]) {
            a.remove_all_transitions();
            a.hide();
        }
    }

    destroy() {
        if (this._repaintId) {
            this._arrow.disconnect(this._repaintId);
            this._repaintId = 0;
        }
        this._ring.destroy();
        this._arrow.destroy();
    }
}

// ---------------------------------------------------------------------------
// Search HUD
// ---------------------------------------------------------------------------
class HelpHud {
    constructor(ext) {
        this._ext = ext;
        this._settings = ext.getSettings();
        this._open = false;
        this._items = [];
        this._rows = [];
        this._selected = -1;
        this._gen = 0;
        this._revealGen = 0;
        this._ctx = {};
        this._grab = null;
        this._queryTimeout = 0;
        this._revealTimeout = 0;
        this._persistTimeout = 0;
        this._persistSignals = [];
        this._cancellable = null;
        this._pointer = new PointerOverlay();
    }

    get isOpen() {
        return this._open;
    }

    toggle() {
        if (this._open)
            this.hide();
        else
            this.show();
    }

    show() {
        if (this._open)
            return;
        this._dismissPersistentPointer();
        // Capture the window BEFORE the HUD takes focus.
        const win = global.display.get_focus_window();
        this._ctx = buildContext(win);
        this._ctx.limit = this._settings.get_int('max-results');
        this._cancellable = new Gio.Cancellable();

        const mon = Main.layoutManager.primaryMonitor;
        this._backdrop = new St.Widget({
            style_class: 'ammonite-help-backdrop', reactive: true,
            x: mon.x, y: mon.y, width: mon.width, height: mon.height,
        });
        this._backdrop.connect('button-press-event', () => {
            this.hide();
            return Clutter.EVENT_STOP;
        });
        this._hud = new St.BoxLayout({style_class: 'ammonite-help-hud', vertical: true, reactive: true});
        this._entry = new St.Entry({
            style_class: 'ammonite-help-entry', hint_text: 'Search menus, actions and help',
            can_focus: true, track_hover: true,
        });
        this._scroll = new St.ScrollView({
            style_class: 'ammonite-help-scroll', overlay_scrollbars: true,
            hscrollbar_policy: St.PolicyType.NEVER, vscrollbar_policy: St.PolicyType.AUTOMATIC,
        });
        this._list = new St.BoxLayout({style_class: 'ammonite-help-list', vertical: true});
        this._scroll.set_child(this._list);
        this._status = new St.Label({style_class: 'ammonite-help-status', text: ''});
        this._hud.add_child(this._entry);
        this._hud.add_child(this._scroll);
        this._hud.add_child(this._status);

        Main.layoutManager.uiGroup.add_child(this._backdrop);
        Main.layoutManager.uiGroup.add_child(this._hud);
        this._hud.set_position(
            Math.round(mon.x + (mon.width - 640) / 2),
            Math.round(mon.y + mon.height * 0.16));

        const ct = this._entry.clutter_text;
        this._textId = ct.connect('text-changed', () => this._scheduleQuery());
        this._keyId = ct.connect('key-press-event', (_a, ev) => this._onKey(ev));

        this._grab = Main.pushModal(this._hud, {actionMode: Shell.ActionMode.POPUP});
        if (!this._grab) {
            this._teardown();
            return;
        }
        this._open = true;
        this._entry.grab_key_focus();
        this._setStatus(win ? 'Searching ' + (win.get_title() || 'window') : 'No focused window: showing help only');
        this._runQuery('');
    }

    hide(keepPointer = false) {
        if (!this._open)
            return;
        this._open = false;
        this._teardown();
        if (!keepPointer)
            this._pointer.hide();
    }

    _teardown() {
        this._gen++;
        this._revealGen++;
        for (const id of [this._queryTimeout, this._revealTimeout]) {
            if (id)
                GLib.source_remove(id);
        }
        this._queryTimeout = 0;
        this._revealTimeout = 0;
        if (this._cancellable) {
            this._cancellable.cancel();
            this._cancellable = null;
        }
        if (this._grab) {
            Main.popModal(this._grab);
            this._grab = null;
        }
        if (this._entry && this._textId) {
            const ct = this._entry.clutter_text;
            ct.disconnect(this._textId);
            ct.disconnect(this._keyId);
        }
        this._textId = 0;
        this._keyId = 0;
        if (this._hud) {
            this._hud.destroy();
            this._hud = null;
        }
        if (this._backdrop) {
            this._backdrop.destroy();
            this._backdrop = null;
        }
        this._entry = this._scroll = this._list = this._status = null;
        this._rows = [];
        this._items = [];
        this._selected = -1;
    }

    // -- input ----------------------------------------------------------------
    _onKey(event) {
        const sym = event.get_key_symbol();
        switch (sym) {
        case Clutter.KEY_Escape:
            this.hide();
            return Clutter.EVENT_STOP;
        case Clutter.KEY_Down:
            this._select(wrapIndex(this._selected, 1, this._items.length));
            return Clutter.EVENT_STOP;
        case Clutter.KEY_Up:
            this._select(wrapIndex(this._selected, -1, this._items.length));
            return Clutter.EVENT_STOP;
        case Clutter.KEY_Page_Down:
            this._select(Math.min(this._items.length - 1, Math.max(0, this._selected) + 5));
            return Clutter.EVENT_STOP;
        case Clutter.KEY_Page_Up:
            this._select(Math.max(0, this._selected - 5));
            return Clutter.EVENT_STOP;
        case Clutter.KEY_Return:
        case Clutter.KEY_KP_Enter:
        case Clutter.KEY_ISO_Enter:
            this._activateSelected();
            return Clutter.EVENT_STOP;
        case Clutter.KEY_Tab:
            this._pointAndLeave();
            return Clutter.EVENT_STOP;
        case Clutter.KEY_Right: {
            const ct = this._entry.clutter_text;
            const pos = ct.get_cursor_position();
            if (pos === -1 || pos >= ct.get_text().length) {
                this._pointAndLeave();
                return Clutter.EVENT_STOP;
            }
            return Clutter.EVENT_PROPAGATE;
        }
        default:
            return Clutter.EVENT_PROPAGATE;
        }
    }

    // -- query ----------------------------------------------------------------
    _scheduleQuery() {
        if (this._queryTimeout)
            GLib.source_remove(this._queryTimeout);
        this._queryTimeout = GLib.timeout_add(GLib.PRIORITY_DEFAULT, QUERY_DELAY_MS, () => {
            this._queryTimeout = 0;
            this._runQuery(this._entry ? this._entry.get_text() : '');
            return GLib.SOURCE_REMOVE;
        });
    }

    async _runQuery(text) {
        const gen = ++this._gen;
        try {
            const out = await callService(this._cancellable, 'Query', '(ss)', [JSON.stringify(this._ctx), text]);
            if (gen !== this._gen || !this._open)
                return;
            try {
                this._items = parseItems(out);
            } catch (pe) {
                this._items = [];
                this._render();
                this._setStatus('ammonite-help returned unreadable results: ' + (pe.message || pe));
                return;
            }
            try {
                this._render();
            } catch (re) {
                console.error('ammonite-help: rendering results failed: ' + (re.stack || re));
                this._setStatus('ammonite-help display error: ' + (re.message || re));
                return;
            }
            this._setStatus(this._items.length === 0
                ? 'No matches'
                : this._items.length + ' result' + (this._items.length === 1 ? '' : 's') +
                  '   Enter: do it   Tab/Right: show me   Esc: close');
        } catch (e) {
            if (gen !== this._gen || !this._open)
                return;
            if (e.matches && e.matches(Gio.IOErrorEnum, Gio.IOErrorEnum.CANCELLED))
                return;
            this._items = [];
            try {
                this._render();
            } catch (_re) {
                // ignore secondary render failure
            }
            if (isServiceUnavailable(e)) {
                this._setStatus('ammonite-help service not available: ' + (e.message || e) +
                    '  (start it with: ammonite-help serve)');
            } else {
                console.error('ammonite-help: query failed: ' + (e.stack || e));
                this._setStatus('ammonite-help query failed: ' + (e.message || e));
            }
        }
    }

    _setStatus(text) {
        if (this._status)
            this._status.text = text;
    }

    _render() {
        this._list.destroy_all_children();
        this._rows = [];
        this._items.forEach((item, idx) => {
            const info = kindInfo(item.kind);
            const row = new St.Button({
                style_class: 'ammonite-help-row', reactive: true, can_focus: false, track_hover: true,
                x_expand: true, x_align: Clutter.ActorAlign.FILL,
            });
            if (!item.can_activate && !item.can_point)
                row.add_style_class_name('ammonite-help-disabled');
            const box = new St.BoxLayout({x_expand: true});
            box.add_child(new St.Icon({icon_name: info.icon, style_class: 'ammonite-help-row-icon',
                y_align: Clutter.ActorAlign.CENTER}));
            const text = new St.BoxLayout({vertical: true, x_expand: true});
            text.add_child(new St.Label({text: item.title, style_class: 'ammonite-help-title'}));
            const sub = item.breadcrumb && item.breadcrumb !== item.title ? item.breadcrumb : item.description;
            if (sub)
                text.add_child(new St.Label({text: sub, style_class: 'ammonite-help-crumb'}));
            if (item.kind === 'file' && item.description && item.description !== sub)
                text.add_child(new St.Label({text: item.description, style_class: 'ammonite-help-crumb'}));
            box.add_child(text);
            if (item.accel) {
                box.add_child(new St.Label({text: prettyAccel(item.accel), style_class: 'ammonite-help-accel',
                    y_align: Clutter.ActorAlign.CENTER}));
            }
            box.add_child(new St.Label({text: info.label, style_class: 'ammonite-help-badge ' + info.css,
                y_align: Clutter.ActorAlign.CENTER}));
            row.set_child(box);
            row.connect('clicked', () => {
                this._selected = idx;
                this._activateSelected();
            });
            row.connect('notify::hover', () => {
                if (row.hover)
                    this._select(idx, true);
            });
            this._list.add_child(row);
            this._rows.push(row);
        });
        this._selected = -1;
        if (this._items.length > 0)
            this._select(0);
        else
            this._pointer.hide();
    }

    _select(idx, fromHover = false) {
        if (idx < 0 || idx >= this._rows.length || idx === this._selected)
            return;
        if (this._selected >= 0 && this._rows[this._selected])
            this._rows[this._selected].remove_style_pseudo_class('selected');
        this._selected = idx;
        const row = this._rows[idx];
        row.add_style_pseudo_class('selected');
        if (!fromHover)
            ensureActorVisibleInScrollView(this._scroll, row, Clutter.AnimationMode.EASE_OUT_QUAD);
        this._scheduleReveal();
    }

    // -- pointer ----------------------------------------------------------------
    _scheduleReveal() {
        if (this._revealTimeout)
            GLib.source_remove(this._revealTimeout);
        this._pointer.hide();
        const item = this._items[this._selected];
        if (!item || !item.can_point)
            return;
        const gen = ++this._revealGen;
        this._revealTimeout = GLib.timeout_add(GLib.PRIORITY_DEFAULT, REVEAL_DELAY_MS, () => {
            this._revealTimeout = 0;
            this._reveal(item, gen);
            return GLib.SOURCE_REMOVE;
        });
    }

    async _reveal(item, gen, persist = false) {
        try {
            const out = await callService(this._cancellable, 'Reveal', '(ss)',
                [item.id, JSON.stringify(this._ctx)]);
            if (!persist && (gen !== this._revealGen || !this._open))
                return;
            const res = JSON.parse(out);
            if (res.ok && res.rect) {
                this._pointer.show(res.rect);
                if (persist)
                    this._keepPointer();
            } else if (this._open) {
                this._setStatus('Cannot locate "' + item.title + '" on screen' +
                    (res.error ? ': ' + res.error : ''));
            }
        } catch (e) {
            if (this._open && !(e.matches && e.matches(Gio.IOErrorEnum, Gio.IOErrorEnum.CANCELLED)))
                this._setStatus('Reveal failed: ' + (e.message || e));
        }
    }

    // Right/Tab: close the HUD but leave the arrow until the user acts.
    _pointAndLeave() {
        const item = this._items[this._selected];
        if (!item)
            return;
        if (!item.can_point) {
            this._setStatus('"' + item.title + '" cannot be pointed at; press Enter to run it');
            return;
        }
        const ctx = JSON.stringify(this._ctx);
        this.hide(true);
        // The HUD (and its cancellable) is gone; use a fresh call.
        callService(null, 'Reveal', '(ss)', [item.id, ctx]).then(out => {
            const res = JSON.parse(out);
            if (res.ok && res.rect) {
                this._pointer.show(res.rect);
                this._keepPointer();
            } else {
                Main.notify('Ammonite Help', 'Could not locate "' + item.title + '"' +
                    (res.error ? ': ' + res.error : ''));
            }
        }).catch(e => Main.notify('Ammonite Help', 'Reveal failed: ' + (e.message || e)));
    }

    _keepPointer() {
        this._dismissPersistentPointer(true);
        const secs = this._settings.get_int('pointer-timeout');
        this._persistTimeout = GLib.timeout_add_seconds(GLib.PRIORITY_DEFAULT, secs, () => {
            this._persistTimeout = 0;
            this._dismissPersistentPointer();
            return GLib.SOURCE_REMOVE;
        });
        const armedAt = GLib.get_monotonic_time();
        const dismissIfArmed = () => {
            if (GLib.get_monotonic_time() - armedAt > 500000)
                this._dismissPersistentPointer();
        };
        const stageId = global.stage.connect('captured-event', (_s, ev) => {
            const t = ev.type();
            if (t === Clutter.EventType.BUTTON_PRESS || t === Clutter.EventType.KEY_PRESS ||
                t === Clutter.EventType.TOUCH_BEGIN)
                dismissIfArmed();
            return Clutter.EVENT_PROPAGATE;
        });
        const focusId = global.display.connect('notify::focus-window', dismissIfArmed);
        this._persistSignals = [[global.stage, stageId], [global.display, focusId]];
    }

    _dismissPersistentPointer(keepVisible = false) {
        if (this._persistTimeout) {
            GLib.source_remove(this._persistTimeout);
            this._persistTimeout = 0;
        }
        for (const [obj, id] of this._persistSignals)
            obj.disconnect(id);
        this._persistSignals = [];
        if (!keepVisible && !this._open)
            this._pointer.hide();
    }

    // -- activation ---------------------------------------------------------------
    _activateSelected() {
        const item = this._items[this._selected];
        if (!item)
            return;
        if (!item.can_activate) {
            this._setStatus('"' + item.title + '" is not available right now' +
                (item.can_point ? ' - press Tab to see where it is' : ''));
            return;
        }
        const ctx = JSON.stringify(this._ctx);
        this.hide();
        callService(null, 'Activate', '(ss)', [item.id, ctx]).then(out => {
            const res = JSON.parse(out);
            if (!res.ok)
                Main.notify('Ammonite Help', 'Could not run "' + item.title + '": ' + (res.error || 'failed'));
        }).catch(e => Main.notify('Ammonite Help', 'Activate failed: ' + (e.message || e)));
    }

    destroy() {
        this.hide();
        this._dismissPersistentPointer();
        this._pointer.destroy();
        this._pointer = null;
        this._settings = null;
    }
}

// ---------------------------------------------------------------------------
// Extension entry point
// ---------------------------------------------------------------------------
export default class AmmoniteHelpExtension extends Extension {
    enable() {
        this._settings = this.getSettings();
        this._hud = new HelpHud(this);

        Main.wm.addKeybinding('toggle-shortcut', this._settings, Meta.KeyBindingFlags.IGNORE_AUTOREPEAT,
            Shell.ActionMode.NORMAL | Shell.ActionMode.OVERVIEW, () => this._hud.toggle());

        this._api = {
            Toggle: () => this._hud.toggle(),
            Show: () => this._hud.show(),
            Hide: () => this._hud.hide(),
        };
        this._dbus = Gio.DBusExportedObject.wrapJSObject(SHELL_XML, this._api);
        this._ownerId = Gio.DBus.own_name(Gio.BusType.SESSION, SHELL_NAME, Gio.BusNameOwnerFlags.NONE,
            (conn, _name) => {
                try {
                    this._dbus.export(conn, SHELL_PATH);
                } catch (e) {
                    console.error('ammonite-help: cannot export ' + SHELL_PATH + ': ' + e);
                }
            }, null, null);

        this._panelId = this._settings.connect('changed::show-panel-button', () => this._syncPanelButton());
        this._syncPanelButton();
    }

    _syncPanelButton() {
        const want = this._settings.get_boolean('show-panel-button');
        if (want && !this._button) {
            this._button = new PanelMenu.Button(0.0, 'Ammonite Help', true);
            this._button.add_child(new St.Label({text: '?', y_align: Clutter.ActorAlign.CENTER,
                style: 'font-weight: bold; padding: 0 6px;'}));
            this._button.connect('button-press-event', () => {
                this._hud.toggle();
                return Clutter.EVENT_STOP;
            });
            this._button.connect('touch-event', () => {
                this._hud.toggle();
                return Clutter.EVENT_STOP;
            });
            Main.panel.addToStatusArea('ammonite-help', this._button);
        } else if (!want && this._button) {
            this._button.destroy();
            this._button = null;
        }
    }

    disable() {
        if (this._panelId) {
            this._settings.disconnect(this._panelId);
            this._panelId = 0;
        }
        if (this._button) {
            this._button.destroy();
            this._button = null;
        }
        Main.wm.removeKeybinding('toggle-shortcut');
        if (this._dbus) {
            this._dbus.unexport();
            this._dbus = null;
        }
        if (this._ownerId) {
            Gio.DBus.unown_name(this._ownerId);
            this._ownerId = 0;
        }
        if (this._hud) {
            this._hud.destroy();
            this._hud = null;
        }
        this._api = null;
        this._settings = null;
    }
}
