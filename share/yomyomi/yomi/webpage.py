"""The page in the window (bin/yomyomi) and in the text over videos (strip.py): HTML that takes messages and sends some."""

import json

import gi

gi.require_version("Gdk", "3.0")
gi.require_version("WebKit2", "4.1")
from gi.repository import Gdk, WebKit2


class Page:
    """`view` is the widget. `on_message` gets what the page posts, `on_lost` is called when its process
    has died; without it the page is loaded again."""

    def __init__(self, html, on_message, on_lost=None, transparent=False):
        self.html, self.loaded, self.waiting = html, False, []
        manager = WebKit2.UserContentManager()
        manager.register_script_message_handler("app")
        manager.connect("script-message-received::app", on_message)
        self.view = WebKit2.WebView(web_context=WebKit2.WebContext.new_ephemeral(), user_content_manager=manager)
        # NEVER saves memory. But on a transparent page WebKitGTK 2.54 then wipes out everything
        # but the part that has changed, such as the word under the mouse
        policy = WebKit2.HardwareAccelerationPolicy
        self.view.get_settings().set_hardware_acceleration_policy(policy.ALWAYS if transparent else policy.NEVER)
        self.view.set_background_color(Gdk.RGBA(0, 0, 0, 0 if transparent else 1))
        self.view.connect("load-changed", self.on_load)
        self.view.connect("web-process-terminated", lambda *_: (on_lost or self.load)())
        self.load()

    def load(self):
        self.loaded = False
        self.view.load_html(self.html, None)

    def on_load(self, _view, what):
        if what == WebKit2.LoadEvent.FINISHED:
            self.loaded = True
            for d in self.waiting:
                self.send(**d)
            self.waiting = []

    def send(self, **d):
        """Now, or once the page is there."""
        if self.loaded:
            self.view.evaluate_javascript(f"receive({json.dumps(d)})", -1, None, None, None, None)
        else:
            self.waiting.append(d)
