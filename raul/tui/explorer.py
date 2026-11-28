"""Searchable profile, browser and capability explorer with explicit actions."""

from rich.text import Text
from textual import on
from textual.containers import Horizontal, VerticalScroll
from textual.message import Message
from textual.widgets import Button, Input, OptionList, Static, Tab, Tabs
from textual.widgets.option_list import Option

from .screens import safe_text


class Explorer(VerticalScroll):
    class Inspect(Message):
        def __init__(self, view):
            super().__init__()
            self.view = view

    class Command(Message):
        def __init__(self, text, label=None):
            super().__init__()
            self.text, self.label = text, label

    class Insert(Message):
        def __init__(self, text):
            super().__init__()
            self.text = text

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.view = "profiles"
        self.cache = {}
        self.filtered = []
        self.selected_row = None
        self.enabled = False

    def compose(self):
        yield Tabs(
            Tab("Profiles", id="profiles"),
            Tab("Browsers", id="browsers"),
            Tab("Tools", id="tools"),
            id="views",
        )
        with Horizontal(id="search-row"):
            yield Input(placeholder="Filter profiles…", id="filter")
            yield Button("↻", id="refresh", tooltip="Refresh this view (F5)")
        yield Static(
            "Open a view or refresh to read current information.",
            id="coverage",
            markup=False,
        )
        yield OptionList(id="items", markup=False)
        yield Static("Select an item to see available actions.", id="selection", markup=False)
        with Horizontal(id="item-actions"):
            yield Button("Open window", id="primary")
            yield Button("Open tab", id="secondary")
        yield Button("Show profile tabs", id="inspect")
        yield Button("Close all browsers", id="close-all", variant="error")

    @on(Tabs.TabActivated, "#views")
    def view_changed(self, event):
        self.view = event.tab.id
        self.query_one("#filter", Input).placeholder = f"Filter {self.view}…"
        self.query_one("#filter", Input).value = ""
        self.selected_row = None
        self._render_rows()
        if self.enabled:
            self.action_refresh()

    @on(Button.Pressed, "#refresh")
    def action_refresh(self):
        self.request_refresh()

    @on(Input.Changed, "#filter")
    def filter_changed(self):
        self._render_rows()

    def _render_rows(self):
        data = self.cache.get(self.view, {})
        rows = []
        if self.view == "profiles":
            for p in data.get("profiles", []):
                status = "connected" if p.get("connection") == "connected" else "not connected"
                if not p.get("available", True):
                    status = "unavailable"
                rows.append(
                    {
                        **p,
                        "type": "profile",
                        "label": f"{p['name']} · {p['browser'].title()} · {status}",
                    }
                )
        elif self.view == "browsers":
            for w in data.get("windows", []):
                rows.append(
                    {
                        **w,
                        "type": "window",
                        "label": f"{w['browser']} / {w['profile']} · {len(w['tabs'])} tabs",
                    }
                )
                for tab in w["tabs"]:
                    rows.append(
                        {
                            **tab,
                            "type": "tab",
                            "label": (
                                f"  {tab['title'] or tab['url'] or 'Untitled'} · {w['profile']}"
                            ),
                        }
                    )
        else:
            for tool in data.get("tools", []):
                if ".prepare_" not in tool["name"] and tool["name"] not in {
                    "browser.open",
                    "browser.close",
                }:
                    rows.append({**tool, "type": "tool", "label": tool["name"]})
        query = self.query_one("#filter", Input).value.casefold()
        self.filtered = [
            row for row in rows if query in (row["label"] + " " + row.get("url", "")).casefold()
        ]
        items = self.query_one("#items", OptionList)
        items.clear_options()
        items.add_options(
            [
                Option(Text(safe_text(row["label"]).replace("\n", " ")), id=f"row-{i}")
                for i, row in enumerate(self.filtered)
            ]
        )
        items.highlighted = None
        self.selected_row = None
        self._set_actions()
        warnings = data.get("warnings", [])
        summary = (
            f"{len(self.filtered)} matching items"
            if rows
            else "No information loaded. Refresh to inspect."
        )
        if data and not rows:
            summary = "No matching items visible."
        if self.view == "browsers":
            summary += " Connected / Guest only; private and unconnected excluded."
        if warnings:
            summary += "\nUnavailable: " + "; ".join(warnings)
        self.query_one("#coverage", Static).update(Text(safe_text(summary)))

    @on(OptionList.OptionSelected, "#items")
    def select_item(self, event):
        self.selected_row = self.filtered[event.option_index]
        row = self.selected_row
        detail = row.get("description") or row.get("url") or row.get("name") or row["label"]
        self.query_one("#selection", Static).update(Text(safe_text(detail)))
        self._set_actions()

    def _set_actions(self):
        row = self.selected_row
        kind = row.get("type") if row else None
        self.query_one("#primary", Button).label = (
            "Use example"
            if kind == "tool"
            else ("Open window" if self.view == "profiles" else "Close selected")
        )
        self.query_one("#secondary").display = self.view == "profiles"
        self.query_one("#inspect").display = self.view == "profiles"
        self.query_one("#close-all").display = self.view == "browsers"
        self.enable(self.enabled)

    @on(Button.Pressed, "#primary")
    @on(Button.Pressed, "#secondary")
    @on(Button.Pressed, "#inspect")
    def item_action(self, event):
        row = self.selected_row
        if not row:
            return
        if row["type"] == "profile":
            browser, profile = row["browser"], row["id"]
            if event.button.id == "inspect":
                text = f"List tabs in {profile} profile in {browser}"
            else:
                kind = "tab" if event.button.id == "secondary" else "window"
                text = f"Open a {kind} in {profile} profile in {browser}"
            self._submit("command", text, f"{event.button.label}: {row['name']} ({browser})")
        elif row["type"] in {"tab", "window"}:
            key = row["key"] if row["type"] == "tab" else row["id"]
            self._submit("command", f"Close {row['type']} {key}")
        else:
            example = {
                "clock.now": "What time is it?",
                "notes.append": "Write down ",
                "notes.read": "Read my notes",
                "timers.set": "Start a timer for 5 minutes",
                "timers.cancel": "List timers",
                "system.volume": "Increase volume by 5 percent",
                "system.brightness": "Set brightness to 40 percent",
                "system.mute": "Toggle mute",
                "system.open_app": "Open editor",
                "browser.profile_alias": "Use Work as an alias for Professional in Brave",
                "history.search": "Search my history for ",
                "history.read": "Read my conversation history",
                "browser.profiles": "List available profiles in Brave",
                "browser.list": "List browser tabs",
            }.get(row["name"], "/tools")
            self.post_message(self.Insert(example))

    @on(Button.Pressed, "#close-all")
    def close_all(self):
        self._submit("command", "Close all browsers")

    def on_mount(self):
        self._set_actions()

    def accept(self, view, data):
        self.cache[view] = data
        if self.view == view:
            self._render_rows()

    def enable(self, enabled):
        self.enabled = enabled
        if not self.is_mounted:
            return
        for selector in ("#refresh", "#views"):
            self.query_one(selector).disabled = not enabled
        usable = bool(enabled and self.selected_row and self.selected_row.get("available", True))
        for selector in ("#primary", "#secondary", "#inspect"):
            self.query_one(selector).disabled = not usable
        self.query_one("#close-all").disabled = not enabled or not self.cache.get(
            "browsers", {}
        ).get("windows")

    def request_refresh(self):
        if self.enabled:
            self.post_message(self.Inspect(self.view))

    def _submit(self, kind, value, label=None):
        if self.enabled:
            self.post_message(self.Command(value, label))

    def open_view(self, view):
        previous = self.view
        self.query_one("#views", Tabs).active = view
        if previous == view:
            self.request_refresh()
        self.query_one("#filter", Input).focus()
