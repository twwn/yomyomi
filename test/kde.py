"""A stand-in for KDE's compositor and for the desktop portal, on the D-Bus of the session. It runs the scripts that it
gets, with windows that `Do` sets up."""

import json
import sys

import gi

gi.require_version("JavaScriptCore", "4.1")
from gi.repository import Gio, GLib, JavaScriptCore

INTERFACES = """<node>
    <interface name="org.kde.kwin.Scripting">
        <method name="loadScript"><arg type="s" direction="in"/><arg type="s" direction="in"/><arg type="i" direction="out"/></method>
        <method name="start"/>
        <method name="unloadScript"><arg type="s" direction="in"/><arg type="b" direction="out"/></method>
        <method name="loaded"><arg type="i" direction="out"/></method>
        <method name="Do"><arg type="s" direction="in"/><arg type="s" direction="out"/></method>
    </interface>
    <interface name="org.freedesktop.portal.Screenshot">
        <method name="Screenshot"><arg type="s" direction="in"/><arg type="a{sv}" direction="in"/><arg type="o" direction="out"/></method>
    </interface>
</node>"""
WORLD = """
// Qt has none of these
for (const name of ["findLast", "findLastIndex", "at", "toSorted", "toReversed", "with"]) delete Array.prototype[name];
var said = [];
var waiting = [];
var callDBus = (...call) => said.push(call.map((x) => typeof x === "function" ? waiting.push(x) - 1 : x));
var signals = (x, ...names) => {
    for (const name of names) {
        const known = [];
        x[name] = (...a) => known.forEach((f) => f(...a));
        x[name].connect = (f) => known.push(f);
    }
    return x;
};
var desktops = [{ id: "a", name: "Desktop 1" }, { id: "b", name: "Desktop 2" }];
var workspace = signals({
    stackingOrder: [], currentActivity: "home", activeWindow: null, currentDesktop: desktops[0],
    currentDesktopForScreen: (screen) => screen === "second" ? desktops[1] : workspace.currentDesktop,
}, "windowAdded", "windowRemoved", "currentDesktopChanged", "currentActivityChanged");
var add = (pid, resourceClass, x, y, width, height, more) => {
    const w = signals({
        pid, resourceClass, normalWindow: true, minimized: false, hidden: false, fullScreen: false,
        onAllDesktops: false, desktops: [desktops[0]], activities: [], output: "first",
        frameGeometry: { x, y, width, height },
        get clientGeometry() {
            const g = this.frameGeometry;
            return { x: g.x + 1, y: g.y + 30.4, width: g.width - 2, height: g.height - 31 };
        },
        ...more,
    }, "clientGeometryChanged", "stackingOrderChanged", "minimizedChanged", "desktopsChanged", "activitiesChanged");
    workspace.stackingOrder.push(w);
    workspace.windowAdded(w);
    return w;
};
var close = (w) => {
    w.deleted = true;
    workspace.windowRemoved(w);
    workspace.stackingOrder.splice(workspace.stackingOrder.indexOf(w), 1);
};
"""

bus = Gio.bus_get_sync(Gio.BusType.SESSION)
loop, world, scripts, waits, answers = GLib.MainLoop(), JavaScriptCore.Context(), {}, {}, sys.argv[1:]


def run(code):
    found = world.evaluate(code, -1)
    if wrong := world.get_exception():
        world.clear_exception()
        return wrong.to_string()
    for name, path, interface, method, text, *then in json.loads(
        world.evaluate("JSON.stringify(said.splice(0))", -1).to_string()
    ):

        def answered(_bus, result, then=then):
            answer = bus.call_finish(result).unpack()
            if then:
                run(f"waiting[{then[0]}](...{json.dumps(answer)})")

        bus.call(name, path, interface, method, GLib.Variant("(s)", (text,)), None, 0, -1, None, answered)
    return found.to_string()


def start(path):
    with open(path, encoding="utf-8") as f:
        run(f"(() => {{ {f.read()} }})()")


def called(_bus, sender, path, _interface, method, given, invocation):
    given = given.unpack()
    match method:
        case "loadScript":
            answer = GLib.Variant("(i)", (len(scripts),))
            scripts[given[1]] = waits[given[1]] = given[0]
        case "start":
            answer = None
            for name in tuple(waits):
                GLib.idle_add(start, waits.pop(name))
        case "unloadScript":
            answer = GLib.Variant("(b)", (scripts.pop(given[0], None) is not None,))
        case "loaded":
            answer = GLib.Variant("(i)", (len(scripts),))
        case "Do":
            answer = GLib.Variant("(s)", (run(given[0]),))
        case "Screenshot":
            request = (
                f"/org/freedesktop/portal/desktop/request/{sender[1:].replace('.', '_')}/{given[1]['handle_token']}"
            )
            answer = GLib.Variant("(o)", (request,))
            assert given[1]["interactive"]  # or the user could not select anything
            say = answers.pop(0)
            if say == "ends":
                GLib.timeout_add(100, loop.quit)
                return invocation.return_value(answer)
            status, uri = (0, say) if say.startswith("file:") else (int(say), None)
            results = {"uri": GLib.Variant("s", uri)} if uri else {}
            signal = GLib.Variant("(ua{sv})", (status, results))
            GLib.idle_add(
                lambda: bus.emit_signal(sender, request, "org.freedesktop.portal.Request", "Response", signal) and False
            )
    return invocation.return_value(answer)


def serve(path, name):
    interface = Gio.DBusNodeInfo.new_for_xml(INTERFACES).lookup_interface(name)
    bus.register_object_with_closures2(path, interface, called, None, None)


run(WORLD)
serve("/Scripting", "org.kde.kwin.Scripting")
serve("/org/freedesktop/portal/desktop", "org.freedesktop.portal.Screenshot")
names = ["org.kde.KWin", "org.freedesktop.portal.Desktop"]


def acquired(_bus, name):
    names.remove(name)
    if not names:
        print("ready", flush=True)


for name in tuple(names):
    Gio.bus_own_name_on_connection(bus, name, 0, acquired, None)
loop.run()
