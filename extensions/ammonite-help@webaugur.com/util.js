// Pure helpers for the ammonite-help Shell extension.
// No imports from gnome-shell so they can be unit-tested with plain gjs.
// SPDX-License-Identifier: GPL-3.0-or-later

function safe(obj, method, fallback) {
    try {
        if (!obj || typeof obj[method] !== 'function')
            return fallback;
        const v = obj[method]();
        return v === null || v === undefined ? fallback : v;
    } catch (_e) {
        return fallback;
    }
}

function rectOf(r) {
    if (!r)
        return null;
    return {x: r.x, y: r.y, width: r.width, height: r.height};
}

// Capture everything ammonite-help needs from a Meta.Window (or a mock).
export function buildContext(win) {
    if (!win)
        return {};
    const appId = safe(win, 'get_gtk_application_id', '') || safe(win, 'get_sandboxed_app_id', '');
    return {
        pid: safe(win, 'get_pid', 0),
        app_id: appId,
        wm_class: safe(win, 'get_wm_class', ''),
        title: safe(win, 'get_title', ''),
        frame_rect: rectOf(safe(win, 'get_frame_rect', null)),
        buffer_rect: rectOf(safe(win, 'get_buffer_rect', null)),
        gtk_bus_name: safe(win, 'get_gtk_unique_bus_name', ''),
        gtk_app_path: safe(win, 'get_gtk_application_object_path', ''),
        gtk_window_path: safe(win, 'get_gtk_window_object_path', ''),
        gtk_menubar_path: safe(win, 'get_gtk_menubar_object_path', ''),
        gtk_app_menu_path: safe(win, 'get_gtk_app_menu_object_path', ''),
    };
}

export const KIND_INFO = {
    menu: {label: 'Menu', icon: 'open-menu-symbolic', css: 'kind-menu'},
    action: {label: 'Action', icon: 'system-run-symbolic', css: 'kind-action'},
    widget: {label: 'Control', icon: 'input-mouse-symbolic', css: 'kind-widget'},
    doc: {label: 'Help', icon: 'help-browser-symbolic', css: 'kind-doc'},
};

export function kindInfo(kind) {
    return KIND_INFO[kind] || KIND_INFO.action;
}

export function parseItems(json) {
    const v = JSON.parse(json);
    return Array.isArray(v) ? v : [];
}

// Keep the selection index inside [0, length) (wrapping); -1 when empty.
export function wrapIndex(index, delta, length) {
    if (length <= 0)
        return -1;
    if (index < 0)
        return delta >= 0 ? 0 : length - 1;
    return (((index + delta) % length) + length) % length;
}

// Pretty-print a GTK accelerator such as <Control><Shift>s -> Ctrl+Shift+S
export function prettyAccel(accel) {
    if (!accel)
        return '';
    const names = {Control: 'Ctrl', Primary: 'Ctrl', Shift: 'Shift', Alt: 'Alt', Super: 'Super', Meta: 'Meta'};
    const mods = [];
    const re = /<([A-Za-z]+)>/g;
    let m;
    while ((m = re.exec(accel)) !== null)
        mods.push(names[m[1]] || m[1]);
    let key = accel.replace(/<[A-Za-z]+>/g, '');
    if (key.length === 1)
        key = key.toUpperCase();
    return mods.concat([key]).join('+');
}

export function ringRect(rect, pad = 4) {
    return {x: rect.x - pad, y: rect.y - pad, width: rect.width + 2 * pad, height: rect.height + 2 * pad};
}

// Where to put a right-pointing arrow glyph of size {width, height} so it
// points at rect.  Returns the visual centre, a rotation (degrees, around the
// centre) and the bob direction.  Preference: left, above, below, right.
export function arrowPlacement(rect, monitor, size = {width: 36, height: 28}, gap = 8) {
    const w = size.width;
    const h = size.height;
    const midX = rect.x + rect.width / 2;
    const midY = rect.y + rect.height / 2;
    const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
    const mx2 = monitor.x + monitor.width;
    const my2 = monitor.y + monitor.height;

    const options = [
        {side: 'left', rotation: 0, cx: rect.x - gap - w / 2, cy: midY, bob: [1, 0],
            fits: rect.x - gap - w >= monitor.x},
        {side: 'above', rotation: 90, cx: midX, cy: rect.y - gap - w / 2, bob: [0, 1],
            fits: rect.y - gap - w >= monitor.y},
        {side: 'below', rotation: -90, cx: midX, cy: rect.y + rect.height + gap + w / 2, bob: [0, -1],
            fits: rect.y + rect.height + gap + w <= my2},
        {side: 'right', rotation: 180, cx: rect.x + rect.width + gap + w / 2, cy: midY, bob: [-1, 0],
            fits: rect.x + rect.width + gap + w <= mx2},
    ];
    let pick = options.find(o => o.fits);
    if (!pick)
        pick = options[0];
    const horizontal = pick.rotation === 0 || pick.rotation === 180;
    const vw = horizontal ? w : h;
    const vh = horizontal ? h : w;
    return {
        side: pick.side,
        rotation: pick.rotation,
        cx: clamp(pick.cx, monitor.x + vw / 2, mx2 - vw / 2),
        cy: clamp(pick.cy, monitor.y + vh / 2, my2 - vh / 2),
        bob: pick.bob,
    };
}
