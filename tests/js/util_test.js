// Run with: gjs -m tests/js/util_test.js
import {buildContext, arrowPlacement, ringRect, wrapIndex, prettyAccel, kindInfo, parseItems}
    from '../../extensions/ammonite-help@webaugur.com/util.js';

function eq(a, b, msg) {
    if (JSON.stringify(a) !== JSON.stringify(b))
        throw new Error('FAIL ' + msg + ': got ' + JSON.stringify(a) + ' want ' + JSON.stringify(b));
}

// Mock Meta.Window
const win = {
    get_pid: () => 1234,
    get_wm_class: () => 'Nautilus',
    get_title: () => 'Files',
    get_frame_rect: () => ({x: 10, y: 20, width: 800, height: 600}),
    get_buffer_rect: () => ({x: 0, y: 0, width: 840, height: 640}),
    get_gtk_application_id: () => 'org.gnome.Nautilus',
    get_gtk_unique_bus_name: () => ':1.77',
    get_gtk_application_object_path: () => '/org/gnome/Nautilus',
    get_gtk_window_object_path: () => '/org/gnome/Nautilus/window/1',
    get_gtk_menubar_object_path: () => null,
    get_gtk_app_menu_object_path: () => {
        throw new Error('boom');
    },
};
const ctx = buildContext(win);
eq(ctx.pid, 1234, 'pid');
eq(ctx.gtk_bus_name, ':1.77', 'bus name');
eq(ctx.gtk_menubar_path, '', 'null -> empty');
eq(ctx.gtk_app_menu_path, '', 'throwing getter -> empty');
eq(ctx.frame_rect, {x: 10, y: 20, width: 800, height: 600}, 'frame');
eq(buildContext(null), {}, 'no window');
eq(buildContext({}).pid, 0, 'missing methods');

const mon = {x: 0, y: 0, width: 1920, height: 1080};
const size = {width: 36, height: 28};
let p = arrowPlacement({x: 500, y: 300, width: 100, height: 30}, mon, size);
eq([p.side, p.rotation, p.cx, p.cy], ['left', 0, 500 - 8 - 18, 315], 'left placement');
p = arrowPlacement({x: 2, y: 300, width: 100, height: 30}, mon, size);
eq(p.side, 'above', 'no room on the left -> above');
eq(p.rotation, 90, 'pointing down');
p = arrowPlacement({x: 2, y: 2, width: 100, height: 30}, mon, size);
eq(p.side, 'below', 'corner -> below');
eq(p.rotation, -90, 'pointing up');
p = arrowPlacement({x: 0, y: 0, width: 1920, height: 1080}, mon, size);
eq(p.cx >= 14 && p.cx <= 1920 - 14 && p.cy >= 18 && p.cy <= 1080 - 18, true, 'clamped inside monitor');
p = arrowPlacement({x: 1900, y: 400, width: 20, height: 20}, {x: 1900, y: 0, width: 20, height: 1080}, size);
eq(['left', 'above', 'below', 'right'].includes(p.side), true, 'always yields a side');
eq(ringRect({x: 10, y: 10, width: 20, height: 20}, 4), {x: 6, y: 6, width: 28, height: 28}, 'ring');

eq(wrapIndex(-1, 1, 5), 0, 'wrap start');
eq(wrapIndex(-1, -1, 5), 4, 'wrap start up');
eq(wrapIndex(4, 1, 5), 0, 'wrap end');
eq(wrapIndex(0, -1, 5), 4, 'wrap top');
eq(wrapIndex(2, 1, 0), -1, 'empty');
eq(prettyAccel('<Control><Shift>s'), 'Ctrl+Shift+S', 'accel');
eq(prettyAccel('<Primary>F5'), 'Ctrl+F5', 'accel F5');
eq(prettyAccel(''), '', 'no accel');
eq(kindInfo('doc').label, 'Help', 'doc badge');
eq(kindInfo('???').label, 'Action', 'unknown kind');
eq(parseItems('[{"id":"a"}]').length, 1, 'parse');
eq(parseItems('{}').length, 0, 'parse non-array');

// --- ensureActorVisibleInScrollView (GNOME 50: MiscUtil helper moved) ---
import {ensureActorVisibleInScrollView, isServiceUnavailable}
    from '../../extensions/ammonite-help@webaugur.com/util.js';

function mkActor(y1, y2, parent) {
    return {get_allocation_box: () => ({y1, y2}), get_parent: () => parent};
}
function mkScroll(value, pageSize, upper) {
    const adj = {value, eased: [], get_values() { return [this.value, 0, upper, 1, pageSize, pageSize]; },
        ease(v) { this.eased.push(v); this.value = v; }};
    const sv = {vadjustment: adj, get_effect: () => null, get_parent: () => null};
    return [sv, adj];
}
{
    // 10 rows of 30px in a 300px-tall list, viewport 120px, scrolled to top
    const [sv, adj] = mkScroll(0, 120, 300);
    const list = mkActor(0, 300, sv);
    const row7 = mkActor(210, 240, list);
    eq(ensureActorVisibleInScrollView(sv, row7), true, 'scroll down ok');
    eq(adj.eased, [120], 'scroll down to show row bottom');
    const row0 = mkActor(0, 30, list);
    eq(ensureActorVisibleInScrollView(sv, row0), true, 'scroll up ok');
    eq(adj.eased, [120, 0], 'scroll up to row top');
    const row4 = mkActor(120, 150, list);   // fully inside 120..240? bottom 150 yes
    adj.value = 100;
    eq(ensureActorVisibleInScrollView(sv, row4), true, 'already visible');
    eq(adj.eased.length, 2, 'no move when visible');
    // nested: row inside a box inside the list
    const inner = mkActor(5, 295, list);
    const nested = mkActor(200, 230, inner);
    adj.value = 0;
    ensureActorVisibleInScrollView(sv, nested);
    eq(adj.eased[2], 115, 'nested offsets summed');
    // actor outside the scroll view: no throw
    eq(ensureActorVisibleInScrollView(sv, mkActor(0, 10, null)), false, 'outside -> false');
    eq(ensureActorVisibleInScrollView(null, row0), false, 'null scroll -> false');
    // legacy fallback: vscroll.adjustment
    const legacyAdj = {value: 0, eased: [], get_values() { return [0, 0, 300, 1, 120, 120]; }, ease(v) { this.eased.push(v); }};
    const legacy = {vscroll: {adjustment: legacyAdj}, get_parent: () => null};
    ensureActorVisibleInScrollView(legacy, mkActor(210, 240, legacy));
    eq(legacyAdj.eased, [120], 'legacy vscroll fallback');
}
{
    const dbusErr = msg => ({message: msg, matches: () => false});
    eq(isServiceUnavailable(new TypeError('MiscUtil.ensureActorVisibleInScrollView is not a function')), false, 'TypeError not service');
    eq(isServiceUnavailable(dbusErr('GDBus.Error:org.freedesktop.DBus.Error.ServiceUnknown: The name com.webaugur.AmmoniteHelp was not provided by any .service files')), true, 'ServiceUnknown');
    eq(isServiceUnavailable(dbusErr('GDBus.Error:org.freedesktop.DBus.Error.NoReply: Message recipient disconnected')), true, 'NoReply');
    eq(isServiceUnavailable(dbusErr('GDBus.Error:org.freedesktop.DBus.Error.UnknownMethod: No such method')), false, 'method error is not unavailable');
}

print('JS UTIL OK');
