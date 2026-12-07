#!/usr/bin/env python3
"""Immutable benchmark harness for android-browser-bridge (Lane A: Python MCP + Lane B: JS extension).

Zero third-party dependencies. Measures:
- Compute / Protocol latency: wall_ms, broker_rtts
- AI Logic / Tool-Design efficiency: llm_turns, mcp_calls, payload_bytes
- Lane B extension sub-benchmark: ext_native_supported (/4), ext_read_ms
"""

import argparse
import json
import os
import statistics
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import mcp_server  # noqa: E402


# ---------------------------------------------------------------------------
# Simulated Realistic Browser Harness (extension v1.0.6 on pad3-nightly)
# ---------------------------------------------------------------------------

def _make_filler_text(prefix: str, target_len: int = 2200) -> str:
    chunk = (
        "Android Browser Bridge benchmark content block with realistic navigation, "
        "article body, metadata, and status indicators for compaction testing. "
    )
    out = [prefix, "\n"]
    cur = len(prefix) + 1
    idx = 0
    while cur < target_len:
        line = f"[p{idx}] {chunk}"
        out.append(line)
        cur += len(line)
        idx += 1
    return "".join(out)


def _make_filler_elements(start_idx: int, count: int, base_y: int = 120) -> list:
    els = []
    for i in range(count):
        n = start_idx + i
        els.append({
            "ref": f"e{n}",
            "role": "link" if i % 2 == 0 else "button",
            "name": f"Item {n}",
            "accessibleName": f"Item {n}",
            "selector": f"#item-{n}",
            "tagName": "A" if i % 2 == 0 else "BUTTON",
            "rect": {"x": 20, "y": base_y + (i * 28), "width": 160, "height": 24},
        })
    return els


class SimulatedBroker:
    """Realistic fake of LOCAL_BROKER for pad3-nightly running extension v1.0.6."""

    def __init__(self, latency_scale: float = 0.05):
        self.latency_scale = latency_scale
        self.broker_rtts = 0
        self.device = "pad3-nightly"
        self.tabs = {}
        self.next_tab_id = 10
        self.doc_counter = 1
        self.state_flags = {}

    def _sleep(self, ms: float) -> None:
        if ms > 0 and self.latency_scale > 0:
            time.sleep((ms / 1000.0) * self.latency_scale)

    def _new_doc_id(self) -> str:
        self.doc_counter += 1
        return f"doc-{self.doc_counter}"

    def _make_page(self, url: str, title: str, kind: str = "generic") -> dict:
        elements = []
        if kind == "home":
            elements = [
                {"ref": "e1", "role": "link", "name": "Dashboard", "accessibleName": "Dashboard",
                 "selector": "#nav-dashboard", "tagName": "A",
                 "rect": {"x": 20, "y": 40, "width": 120, "height": 28}},
            ] + _make_filler_elements(2, 34, base_y=90)
            text = _make_filler_text(f"Home Page ({url}) - Welcome to the portal.")
        elif kind == "dashboard":
            elements = [
                {"ref": "e1", "role": "heading", "name": "Dashboard Overview", "accessibleName": "Dashboard Overview",
                 "selector": "#dash-heading", "tagName": "H1",
                 "rect": {"x": 20, "y": 40, "width": 240, "height": 32}},
            ] + _make_filler_elements(2, 34, base_y=90)
            text = _make_filler_text(f"Dashboard ({url}) - Metrics and live telemetry ready.")
        elif kind == "modal":
            elements = [
                {"ref": "e1", "role": "button", "name": "Open Modal", "accessibleName": "Open Modal",
                 "selector": "#open-modal", "tagName": "BUTTON",
                 "rect": {"x": 20, "y": 60, "width": 140, "height": 36}},
            ] + _make_filler_elements(2, 34, base_y=120)
            text = _make_filler_text(f"Modal Demo ({url}) - Click Open Modal to continue.")
        elif kind == "editor":
            elements = [
                {"ref": "e1", "role": "textbox", "name": "Title", "accessibleName": "Title",
                 "selector": "#title-input", "tagName": "INPUT", "type": "text", "value": "",
                 "rect": {"x": 20, "y": 80, "width": 300, "height": 36}},
                {"ref": "e2", "role": "button", "name": "Publish", "accessibleName": "Publish",
                 "selector": "#publish-btn", "tagName": "BUTTON",
                 "rect": {"x": 20, "y": 1400, "width": 140, "height": 40}},
            ] + _make_filler_elements(3, 33, base_y=140)
            text = _make_filler_text(f"Article Editor ({url}) - Draft ready.")
        elif kind == "aria_form":
            elements = [
                {"ref": "e1", "role": "textbox", "name": "Full Name", "accessibleName": "Full Name",
                 "selector": "#name-input", "tagName": "INPUT", "type": "text", "value": "",
                 "rect": {"x": 20, "y": 70, "width": 280, "height": 34}},
                {"ref": "e2", "role": "checkbox", "name": "Agree to terms", "accessibleName": "Agree to terms",
                 "selector": "#agree-chk", "tagName": "DIV", "checked": False,
                 "rect": {"x": 20, "y": 120, "width": 220, "height": 28}},
                {"ref": "e3", "role": "listbox", "name": "Role", "accessibleName": "Role",
                 "selector": "#role-listbox", "tagName": "DIV", "value": "",
                 "options": [{"value": "viewer", "text": "Viewer"},
                             {"value": "editor", "text": "Editor"},
                             {"value": "admin", "text": "Admin"}],
                 "rect": {"x": 20, "y": 165, "width": 220, "height": 34}},
            ] + _make_filler_elements(4, 32, base_y=220)
            text = _make_filler_text(f"Settings ({url}) - Configure profile and permissions.")
        elif kind == "publish_flow":
            elements = [
                {"ref": "e1", "role": "textbox", "name": "Post Title", "accessibleName": "Post Title",
                 "selector": "#post-title", "tagName": "INPUT", "type": "text", "value": "",
                 "rect": {"x": 20, "y": 70, "width": 280, "height": 34}},
                {"ref": "e2", "role": "checkbox", "name": "Accept guidelines", "accessibleName": "Accept guidelines",
                 "selector": "#terms-chk", "tagName": "DIV", "checked": False,
                 "rect": {"x": 20, "y": 120, "width": 220, "height": 28}},
                {"ref": "e3", "role": "listbox", "name": "Category", "accessibleName": "Category",
                 "selector": "#category-lb", "tagName": "DIV", "value": "",
                 "options": [{"value": "general", "text": "General"},
                             {"value": "engineering", "text": "Engineering"}],
                 "rect": {"x": 20, "y": 165, "width": 220, "height": 34}},
                {"ref": "e4", "role": "button", "name": "Publish", "accessibleName": "Publish",
                 "selector": "#publish-btn", "tagName": "BUTTON",
                 "rect": {"x": 20, "y": 1400, "width": 140, "height": 40}},
            ] + _make_filler_elements(5, 31, base_y=220)
            text = _make_filler_text(f"Publish Flow ({url}) - Status: Draft.")
        else:
            elements = _make_filler_elements(1, 35, base_y=60)
            text = _make_filler_text(f"Page ({url}) - {title}")

        return {
            "url": url,
            "title": title,
            "documentId": self._new_doc_id(),
            "readyState": "complete",
            "viewport": {"width": 1280, "height": 720},
            "scroll": {"x": 0, "y": 0, "width": 1280, "height": 2000},
            "text": text,
            "elements": elements,
            "pending_url": None,
            "pending_title": None,
            "pending_kind": None,
            "pending_doc_id": None,
            "nav_complete_at": None,
            "modal_open": False,
            "modal_ready_at": None,
            "dropdown_open_for": None,
        }

    def reset_scenario(self, scenario_name: str) -> None:
        self.broker_rtts = 0
        self.next_tab_id = 10
        self.state_flags = {
            "modal_confirmed": False,
            "published": False,
        }
        if scenario_name == "s1_navigate_read":
            self.tabs = {1: {"id": 1, "active": True, **self._make_page("https://app.example.test/home", "Home", "home")}}
        elif scenario_name == "s2_spa_modal":
            self.tabs = {1: {"id": 1, "active": True, **self._make_page("https://app.example.test/modal-demo", "Modal Demo", "modal")}}
        elif scenario_name == "s3_offscreen_submit":
            self.tabs = {1: {"id": 1, "active": True, **self._make_page("https://app.example.test/editor", "Editor", "editor")}}
        elif scenario_name == "s4_aria_form":
            self.tabs = {1: {"id": 1, "active": True, **self._make_page("https://app.example.test/settings", "Settings", "aria_form")}}
        elif scenario_name == "s5_e2e_workflow":
            self.tabs = {1: {"id": 1, "active": True, **self._make_page("https://app.example.test/home", "Home", "home")}}
        elif scenario_name == "s6_multitab_read":
            self.tabs = {
                1: {"id": 1, "active": True, **self._make_page("https://app.example.test/alpha", "Alpha Tab", "generic")},
                2: {"id": 2, "active": False, **self._make_page("https://app.example.test/beta", "Beta Tab", "generic")},
                3: {"id": 3, "active": False, **self._make_page("https://app.example.test/gamma", "Gamma Tab", "generic")},
            }

    def _kind_for_url(self, url: str) -> tuple:
        if url.endswith("/dashboard"):
            return "dashboard", "Dashboard"
        if url.endswith("/publish-flow"):
            return "publish_flow", "Publish Flow"
        if url.endswith("/modal-demo"):
            return "modal", "Modal Demo"
        if url.endswith("/editor"):
            return "editor", "Editor"
        if url.endswith("/settings"):
            return "aria_form", "Settings"
        return "generic", "Loaded Page"

    def _advance_clock(self, tab: dict) -> None:
        now = time.monotonic()
        if tab.get("pending_url") and tab.get("nav_complete_at") is not None and now >= tab["nav_complete_at"]:
            new_page = self._make_page(tab["pending_url"], tab["pending_title"], tab["pending_kind"])
            new_page["documentId"] = tab["pending_doc_id"]
            tab_id = tab["id"]
            active = tab["active"]
            tab.clear()
            tab.update({"id": tab_id, "active": active, **new_page})
        if tab.get("modal_ready_at") is not None and now >= tab["modal_ready_at"]:
            tab["modal_ready_at"] = None
            tab["modal_open"] = True
            if not any(e.get("selector") == "#confirm-modal" for e in tab["elements"]):
                tab["elements"].insert(0, {
                    "ref": "e_modal_confirm",
                    "role": "button",
                    "name": "Confirm",
                    "accessibleName": "Confirm",
                    "selector": "#confirm-modal",
                    "tagName": "BUTTON",
                    "rect": {"x": 100, "y": 240, "width": 120, "height": 36},
                })
                tab["text"] = "Modal dialog open: Please confirm action.\n" + tab["text"]

    def _get_tab(self, args: dict) -> dict:
        tid = args.get("tabId")
        if tid is not None:
            if tid not in self.tabs:
                raise RuntimeError(f"TAB_NOT_FOUND: Unknown tab {tid}")
            return self.tabs[tid]
        for tab in self.tabs.values():
            if tab.get("active"):
                return tab
        return next(iter(self.tabs.values()))

    def _find_element(self, tab: dict, args: dict) -> dict:
        sel = args.get("selector")
        ref = args.get("ref")
        for el in tab["elements"]:
            if sel and el.get("selector") == sel:
                return el
            if ref and el.get("ref") == ref:
                return el
        raise RuntimeError(f"ELEMENT_NOT_FOUND: No element matching selector={sel!r} ref={ref!r}")

    def _is_in_viewport(self, tab: dict, el: dict) -> bool:
        r = el["rect"]
        sy = tab["scroll"]["y"]
        vh = tab["viewport"]["height"]
        top = r["y"] - sy
        bottom = top + r["height"]
        return bottom > 0 and top < vh

    def _exec_op(self, op: str, args: dict) -> dict:
        if op == "tabs":
            return [{"id": t["id"], "title": t["title"], "url": t["url"], "active": t["active"]} for t in self.tabs.values()]

        if op == "acquire_lease":
            return {"leaseGeneration": "gen-1", "tabId": args.get("tabId", 1)}

        if op == "release_lease":
            return {"ok": True}

        if op == "open":
            url = args["url"]
            kind, title = self._kind_for_url(url)
            new_id = self.next_tab_id
            self.next_tab_id += 1
            for t in self.tabs.values():
                t["active"] = False
            if args.get("waitUntil") == "complete" or args.get("waitForSettle"):
                self._sleep(100.0)
                page = self._make_page(url, title, kind)
                self.tabs[new_id] = {"id": new_id, "active": True, **page}
                res = {"id": new_id, "tabId": new_id, "url": url, "title": title,
                       "documentId": page["documentId"], "readyState": "complete"}
                if args.get("waitForSettle"):
                    res["pageSettle"] = {"stable": True, "reason": "settled", "elapsedMs": round(100.0 * self.latency_scale, 2)}
                return res
            else:
                page = self._make_page("about:blank", "New Tab", "generic")
                page["readyState"] = "loading"
                page["pending_url"] = url
                page["pending_title"] = title
                page["pending_kind"] = kind
                page["pending_doc_id"] = self._new_doc_id()
                page["nav_complete_at"] = time.monotonic() + (0.100 * self.latency_scale)
                self.tabs[new_id] = {"id": new_id, "active": True, **page}
                return {"id": new_id, "tabId": new_id, "url": "about:blank", "readyState": "loading"}

        tab = self._get_tab(args)
        self._advance_clock(tab)

        if op == "foreground":
            for t in self.tabs.values():
                t["active"] = (t["id"] == tab["id"])
            return {"ok": True, "tabId": tab["id"]}

        if op == "navigate":
            url = args["url"]
            kind, title = self._kind_for_url(url)
            if args.get("waitUntil") == "complete" or args.get("waitForSettle"):
                self._sleep(100.0)
                new_page = self._make_page(url, title, kind)
                tab_id = tab["id"]
                active = tab["active"]
                tab.clear()
                tab.update({"id": tab_id, "active": active, **new_page})
                res = {"ok": True, "tabId": tab_id, "url": url, "title": title,
                       "documentId": new_page["documentId"], "readyState": "complete"}
                if args.get("waitForSettle"):
                    res["pageSettle"] = {"stable": True, "reason": "settled", "elapsedMs": round(100.0 * self.latency_scale, 2)}
                return res
            else:
                tab["pending_url"] = url
                tab["pending_title"] = title
                tab["pending_kind"] = kind
                tab["pending_doc_id"] = self._new_doc_id()
                tab["nav_complete_at"] = time.monotonic() + (0.100 * self.latency_scale)
                return {"ok": True, "tabId": tab["id"], "url": tab["url"], "documentId": tab["documentId"]}

        if op == "read":
            max_el = args.get("maxElements", 20)
            text_limit = args.get("textLimit", 2000)
            include_text = args.get("text", True)
            req_fields = args.get("responseFields")
            els = tab["elements"][:max_el]
            if req_fields is not None:
                allowed = set(req_fields) | {"ref", "selector", "role"}
                els = [{k: v for k, v in e.items() if k in allowed} for e in els]
            out = {
                "id": tab["id"],
                "tabId": tab["id"],
                "url": tab["url"],
                "title": tab["title"],
                "documentId": tab["documentId"],
                "readyState": tab["readyState"],
                "viewport": dict(tab["viewport"]),
                "scroll": dict(tab["scroll"]),
                "elements": els,
                "totalElements": len(tab["elements"]),
            }
            if include_text:
                out["text"] = tab["text"][:text_limit]
            return out

        if op == "locate":
            role = args.get("role")
            name = args.get("name")
            sel = args.get("selector")
            tq = args.get("textQuery")
            matched = []
            for e in tab["elements"]:
                if sel and e.get("selector") != sel:
                    continue
                if role and e.get("role") != role:
                    continue
                if name and name.lower() not in str(e.get("name", "")).lower():
                    continue
                if tq and tq.lower() not in str(e.get("name", "")).lower():
                    continue
                matched.append(e)
            max_el = args.get("maxElements", 20)
            return {"tabId": tab["id"], "elements": matched[:max_el]}

        if op == "inspect":
            el = self._find_element(tab, args)
            return dict(el)

        if op == "scroll":
            if args.get("mode") == "intoView":
                el = self._find_element(tab, args)
                tab["scroll"]["y"] = max(0, el["rect"]["y"] - 200)
            else:
                dist = args.get("distance", 400)
                if args.get("direction") == "up":
                    tab["scroll"]["y"] = max(0, tab["scroll"]["y"] - dist)
                else:
                    tab["scroll"]["y"] += dist
            return {"ok": True, "scroll": dict(tab["scroll"])}

        if op == "wait":
            ms = args.get("settleMs") or args.get("timeoutMs") or 120
            self._sleep(min(ms, 500))
            self._advance_clock(tab)
            return {"ok": True, "url": tab["url"], "readyState": tab["readyState"]}

        if op == "click":
            el = self._find_element(tab, args)
            if not self._is_in_viewport(tab, el):
                if args.get("autoScroll"):
                    tab["scroll"]["y"] = max(0, el["rect"]["y"] - 200)
                else:
                    raise RuntimeError("NOT_VISIBLE: Element does not intersect the rendered viewport")

            sel = el.get("selector")
            if sel == "#open-modal":
                if args.get("waitForSettle"):
                    self._sleep(120.0)
                    tab["modal_ready_at"] = time.monotonic() - 0.001
                    self._advance_clock(tab)
                    return {"ok": True, "effect": "dom_changed",
                            "pageSettle": {"stable": True, "reason": "settled", "elapsedMs": round(120.0 * self.latency_scale, 2)}}
                else:
                    tab["modal_ready_at"] = time.monotonic() + (0.120 * self.latency_scale)
                    return {"ok": True, "effect": "no_visible_change"}

            if sel == "#confirm-modal":
                self.state_flags["modal_confirmed"] = True
                tab["modal_open"] = False
                tab["elements"] = [e for e in tab["elements"] if e.get("selector") != "#confirm-modal"]
                return {"ok": True, "effect": "dom_changed"}

            if el.get("role") == "checkbox":
                el["checked"] = not bool(el.get("checked"))
                return {"ok": True, "checked": el["checked"], "effect": "dom_changed"}

            if el.get("role") in ("listbox", "combobox"):
                tab["dropdown_open_for"] = sel
                opts = el.get("options", [])
                for idx, opt in enumerate(opts):
                    opt_sel = f"#opt-{opt['value']}"
                    if not any(e.get("selector") == opt_sel for e in tab["elements"]):
                        tab["elements"].insert(idx, {
                            "ref": f"e_opt_{opt['value']}",
                            "role": "option",
                            "name": opt["text"],
                            "accessibleName": opt["text"],
                            "value": opt["value"],
                            "selector": opt_sel,
                            "tagName": "DIV",
                            "parentListbox": sel,
                            "rect": {"x": 20, "y": 210 + idx * 30, "width": 200, "height": 28},
                        })
                return {"ok": True, "effect": "dom_changed"}

            if el.get("role") == "option":
                parent_sel = el.get("parentListbox")
                for e in tab["elements"]:
                    if e.get("selector") == parent_sel:
                        e["value"] = el["value"]
                tab["elements"] = [e for e in tab["elements"] if e.get("role") != "option"]
                tab["dropdown_open_for"] = None
                return {"ok": True, "selected": el["value"], "effect": "dom_changed"}

            if sel == "#publish-btn":
                self.state_flags["published"] = True
                tab["text"] = "Status: Published\n" + tab["text"]
                return {"ok": True, "effect": "dom_changed"}

            return {"ok": True, "effect": "dom_changed"}

        if op == "fill":
            el = self._find_element(tab, args)
            if not self._is_in_viewport(tab, el):
                if args.get("autoScroll"):
                    tab["scroll"]["y"] = max(0, el["rect"]["y"] - 200)
                else:
                    raise RuntimeError("NOT_VISIBLE: Element does not intersect the rendered viewport")
            el["value"] = args.get("value", "")
            return {"ok": True, "value": el["value"]}

        if op == "check":
            el = self._find_element(tab, args)
            if not self._is_in_viewport(tab, el):
                if args.get("autoScroll"):
                    tab["scroll"]["y"] = max(0, el["rect"]["y"] - 200)
                else:
                    raise RuntimeError("NOT_VISIBLE: Element does not intersect the rendered viewport")
            if el.get("tagName") != "INPUT":
                raise RuntimeError("INVALID_TARGET: check requires checkbox or radio")
            el["checked"] = bool(args.get("checked", True))
            return {"ok": True, "checked": el["checked"]}

        if op == "select":
            el = self._find_element(tab, args)
            if not self._is_in_viewport(tab, el):
                if args.get("autoScroll"):
                    tab["scroll"]["y"] = max(0, el["rect"]["y"] - 200)
                else:
                    raise RuntimeError("NOT_VISIBLE: Element does not intersect the rendered viewport")
            if el.get("tagName") != "SELECT":
                raise RuntimeError("INVALID_TARGET: select requires a select element")
            el["value"] = args.get("value", "")
            return {"ok": True, "value": el["value"]}

        if op == "batch":
            results = []
            inherited = {"tabId": args["tabId"]} if args.get("tabId") is not None else {}
            for step in args.get("steps", []):
                step_args = {**inherited, **step.get("args", {})}
                try:
                    res = self._exec_op(step["op"], step_args)
                    results.append({"op": step["op"], "result": res})
                except Exception as exc:
                    results.append({"op": step["op"], "error": str(exc)})
                    break
            return {"results": results}

        raise RuntimeError(f"UNSUPPORTED_OP: {op}")

    def handle(self, path: str, data: dict) -> dict:
        self.broker_rtts += 1
        self._sleep(50.0)
        if path == "/api/devices":
            return {"devices": [{"device": self.device, "connected": True, "extensionVersion": "1.0.6"}]}
        if path == "/api/metrics":
            return {"commands": self.broker_rtts}
        if path == "/api/execute":
            try:
                result = self._exec_op(data["op"], data.get("args", {}))
                return {"state": "done", "result": result}
            except Exception as exc:
                return {"error": str(exc)}
        return {"error": f"Unknown endpoint: {path}"}


# ---------------------------------------------------------------------------
# Simulated AI Agent Driver (adapts to mcp_server tools/list)
# ---------------------------------------------------------------------------

class AgentDriver:
    """Deterministic simulated AI agent that discovers tools via tools/list and executes scenarios."""

    def __init__(self, device: str = "pad3-nightly"):
        self.device = device
        self.llm_turns = 0
        self.mcp_calls = 0
        self.payload_bytes = 0
        tools_resp = mcp_server.handle({"method": "tools/list"})
        self.tools = {t["name"]: t for t in tools_resp.get("tools", [])}
        cmd_args = self.tools.get("browser_command", {}).get("inputSchema", {}).get("properties", {}).get("args", {}).get("properties", {})
        self.has_macro = "browser_macro" in self.tools
        self.has_auto_scroll = "autoScroll" in cmd_args

    def reset_counters(self) -> None:
        self.llm_turns = 0
        self.mcp_calls = 0
        self.payload_bytes = 0

    def _call_tool(self, name: str, arguments: dict) -> tuple:
        self.mcp_calls += 1
        resp = mcp_server.handle({
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments},
        })
        text = resp["content"][0]["text"]
        self.payload_bytes += len(text.encode("utf-8"))
        data = json.loads(text)
        return bool(resp.get("isError")), data

    def cmd(self, op: str, args: dict = None, **extra) -> tuple:
        payload = {"device": self.device, "op": op, "args": args or {}, **extra}
        return self._call_tool("browser_command", payload)

    def observe(self, tab_id: int, args: dict = None, snapshot_id: str = None) -> tuple:
        payload = {"device": self.device, "tabId": tab_id, "args": args or {}}
        if snapshot_id:
            payload["snapshotId"] = snapshot_id
        return self._call_tool("browser_observe", payload)

    def run_s1_navigate_read(self) -> bool:
        if self.has_macro:
            self.llm_turns += 1
            err, data = self._call_tool("browser_macro", {
                "device": self.device, "macro": "navigate_and_read",
                "args": {"tabId": 1, "url": "https://app.example.test/dashboard"},
            })
            return not err and data.get("url") == "https://app.example.test/dashboard"

        self.llm_turns += 1
        err, _ = self.cmd("navigate", {"tabId": 1, "url": "https://app.example.test/dashboard", "waitUntil": "complete"})
        if err:
            return False
        self.llm_turns += 1
        err, data = self.cmd("read", {"tabId": 1})
        return not err and data.get("url") == "https://app.example.test/dashboard"

    def run_s2_spa_modal(self, broker: SimulatedBroker) -> bool:
        if self.has_macro:
            self.llm_turns += 1
            err, _ = self._call_tool("browser_macro", {
                "device": self.device, "macro": "click_and_confirm_modal",
                "args": {"tabId": 1, "triggerSelector": "#open-modal", "confirmSelector": "#confirm-modal"},
            })
            return not err and broker.state_flags.get("modal_confirmed") is True

        self.llm_turns += 1
        err, res = self.cmd("click", {"tabId": 1, "selector": "#open-modal"})
        if err:
            return False
        if res.get("effect") == "no_visible_change":
            self.llm_turns += 1
            self.cmd("wait", {"tabId": 1, "settleMs": 150})
        self.llm_turns += 1
        err, page = self.cmd("read", {"tabId": 1})
        confirm_el = next((e for e in page.get("elements", []) if e.get("name") == "Confirm" or e.get("selector") == "#confirm-modal"), None)
        if err or not confirm_el:
            return False
        self.llm_turns += 1
        target = {"ref": confirm_el["ref"]} if "ref" in confirm_el else {"selector": "#confirm-modal"}
        err, _ = self.cmd("click", {"tabId": 1, **target})
        return not err and broker.state_flags.get("modal_confirmed") is True

    def run_s3_offscreen_submit(self, broker: SimulatedBroker) -> bool:
        self.llm_turns += 1
        err, _ = self.cmd("fill", {"tabId": 1, "selector": "#title-input", "value": "Release v2"})
        if err:
            return False

        click_args = {"tabId": 1, "selector": "#publish-btn"}
        if self.has_auto_scroll:
            click_args["autoScroll"] = True
        self.llm_turns += 1
        err, res = self.cmd("click", click_args)
        if err and "NOT_VISIBLE" in json.dumps(res):
            self.llm_turns += 1
            err, _ = self.cmd("scroll", {"tabId": 1, "mode": "intoView", "selector": "#publish-btn"})
            if err:
                return False
            self.llm_turns += 1
            err, _ = self.cmd("click", {"tabId": 1, "selector": "#publish-btn"})
        return not err and broker.state_flags.get("published") is True

    def run_s4_aria_form(self, broker: SimulatedBroker) -> bool:
        self.llm_turns += 1
        err, _ = self.cmd("fill", {"tabId": 1, "selector": "#name-input", "value": "Alice"})
        if err:
            return False

        self.llm_turns += 1
        err, res = self.cmd("check", {"tabId": 1, "selector": "#agree-chk", "checked": True})
        if err and "INVALID_TARGET" in json.dumps(res):
            self.llm_turns += 1
            err, _ = self.cmd("click", {"tabId": 1, "selector": "#agree-chk"})
        if err:
            return False

        self.llm_turns += 1
        err, res = self.cmd("select", {"tabId": 1, "selector": "#role-listbox", "value": "editor"})
        if err and "INVALID_TARGET" in json.dumps(res):
            self.llm_turns += 1
            err, _ = self.cmd("click", {"tabId": 1, "selector": "#role-listbox"})
            if err:
                return False
            self.llm_turns += 1
            err, loc = self.cmd("locate", {"tabId": 1, "role": "option", "name": "Editor"})
            if err or not loc.get("elements"):
                return False
            opt_el = loc["elements"][0]
            opt_target = {"ref": opt_el["ref"]} if "ref" in opt_el else {"selector": opt_el["selector"]}
            self.llm_turns += 1
            err, _ = self.cmd("click", {"tabId": 1, **opt_target})
            if err:
                return False

        tab = broker.tabs[1]
        chk = next(e for e in tab["elements"] if e["selector"] == "#agree-chk")
        lb = next(e for e in tab["elements"] if e["selector"] == "#role-listbox")
        return chk.get("checked") is True and lb.get("value") == "editor"

    def run_s5_e2e_workflow(self, broker: SimulatedBroker) -> bool:
        # 1. Open publish-flow
        self.llm_turns += 1
        err, opened = self.cmd("open", {"url": "https://app.example.test/publish-flow", "waitUntil": "complete"})
        if err:
            return False
        tid = opened["tabId"]

        # 2. Initial observation (captures snapshotId for delta)
        self.llm_turns += 1
        err, obs1 = self.observe(tid)
        if err:
            return False
        snap_id = obs1.get("snapshotId")

        # 3. Fill post title
        self.llm_turns += 1
        err, _ = self.cmd("fill", {"tabId": tid, "selector": "#post-title", "value": "Optimization Report"})
        if err:
            return False

        # 4. ARIA checkbox
        self.llm_turns += 1
        err, res = self.cmd("check", {"tabId": tid, "selector": "#terms-chk", "checked": True})
        if err and "INVALID_TARGET" in json.dumps(res):
            self.llm_turns += 1
            err, _ = self.cmd("click", {"tabId": tid, "selector": "#terms-chk"})
        if err:
            return False

        # 5. ARIA dropdown
        self.llm_turns += 1
        err, res = self.cmd("select", {"tabId": tid, "selector": "#category-lb", "value": "engineering"})
        if err and "INVALID_TARGET" in json.dumps(res):
            self.llm_turns += 1
            err, _ = self.cmd("click", {"tabId": tid, "selector": "#category-lb"})
            if err:
                return False
            self.llm_turns += 1
            err, loc = self.cmd("locate", {"tabId": tid, "role": "option", "name": "Engineering"})
            if err or not loc.get("elements"):
                return False
            opt_el = loc["elements"][0]
            opt_target = {"ref": opt_el["ref"]} if "ref" in opt_el else {"selector": opt_el["selector"]}
            self.llm_turns += 1
            err, _ = self.cmd("click", {"tabId": tid, **opt_target})
            if err:
                return False

        # 6. Off-viewport Publish button
        click_args = {"tabId": tid, "selector": "#publish-btn"}
        if self.has_auto_scroll:
            click_args["autoScroll"] = True
        self.llm_turns += 1
        err, res = self.cmd("click", click_args)
        if err and "NOT_VISIBLE" in json.dumps(res):
            self.llm_turns += 1
            err, _ = self.cmd("scroll", {"tabId": tid, "mode": "intoView", "selector": "#publish-btn"})
            if err:
                return False
            self.llm_turns += 1
            err, _ = self.cmd("click", {"tabId": tid, "selector": "#publish-btn"})
            if err:
                return False

        # 7. Verify updated state with delta/observe
        self.llm_turns += 1
        err, obs2 = self.observe(tid, snapshot_id=snap_id)
        return not err and broker.state_flags.get("published") is True and bool(obs2)

    def run_s6_multitab_read(self) -> bool:
        self.llm_turns += 1
        err, tabs_res = self.cmd("tabs", {})
        if err:
            return False
        tab_list = tabs_res if isinstance(tabs_res, list) else tabs_res.get("tabs", [])
        if len(tab_list) < 3:
            return False

        # Parallel read of all 3 tabs in 1 LLM turn
        self.llm_turns += 1
        collected = []
        for t in tab_list[:3]:
            err, r = self.cmd("read", {"tabId": t["id"], "textLimit": 500, "maxElements": 5})
            if err:
                return False
            collected.append((r.get("title"), r.get("url")))
        return len(collected) == 3 and all(title and url for title, url in collected)


# ---------------------------------------------------------------------------
# Lane B: Extension JS Sub-Benchmark (Node.js)
# ---------------------------------------------------------------------------

LANE_B_NODE_SCRIPT = r"""
const fs = require('node:fs');
const vm = require('node:vm');
const { performance } = require('node:perf_hooks');

let handler;
let scrollY = 0;

function makeEl(opts) {
  const attrs = Object.assign({}, opts.attrs || {});
  const el = {
    tagName: opts.tagName || 'DIV',
    type: opts.type || '',
    id: opts.id || '',
    value: opts.value || '',
    checked: Boolean(opts.checked),
    nodeType: 1,
    isConnected: true,
    parentElement: null,
    innerText: opts.innerText || '',
    textContent: opts.innerText || '',
    options: opts.options || [],
    getRootNode: () => document,
    getAttribute: a => (a in attrs ? attrs[a] : null),
    setAttribute: (a, v) => { attrs[a] = String(v); },
    hasAttribute: a => (a in attrs),
    matches: () => false,
    focus() {},
    blur() {},
    click() {
      if (attrs.role === 'checkbox' || attrs.role === 'switch') {
        attrs['aria-checked'] = attrs['aria-checked'] === 'true' ? 'false' : 'true';
      }
      if (opts.onClick) opts.onClick();
    },
    scrollIntoView() {
      if (opts.baseY > 700) {
        scrollY = opts.baseY - 200;
      }
    },
    dispatchEvent() { return true; },
    getBoundingClientRect() {
      const y = (opts.baseY !== undefined ? opts.baseY : 20) - scrollY;
      return { x: 10, y, left: 10, top: y, right: 130, bottom: y + 30, width: 120, height: 30 };
    },
    querySelectorAll: s => (opts.children && opts.children[s]) ? opts.children[s] : [],
    querySelector: s => (opts.children && opts.children[s] && opts.children[s][0]) || null,
  };
  return el;
}

const ariaChk = makeEl({ id: 'aria-chk', tagName: 'DIV', innerText: 'Agree', attrs: { role: 'checkbox', 'aria-checked': 'false' }, baseY: 40 });
const ariaSw = makeEl({ id: 'aria-sw', tagName: 'DIV', innerText: 'Dark Mode', attrs: { role: 'switch', 'aria-checked': 'false' }, baseY: 80 });
const opt1 = makeEl({ id: 'o1', tagName: 'DIV', innerText: 'Alpha', attrs: { role: 'option', 'data-value': 'opt1' }, baseY: 130 });
const opt2 = makeEl({ id: 'o2', tagName: 'DIV', innerText: 'Beta', attrs: { role: 'option', 'data-value': 'opt2' }, baseY: 160 });
const ariaLb = makeEl({
  id: 'aria-lb', tagName: 'DIV', innerText: 'Choice',
  attrs: { role: 'listbox' }, baseY: 120,
  children: { '[role="option"]': [opt1, opt2], '[role=option]': [opt1, opt2] }
});
const offscreenBtn = makeEl({ id: 'offscreen-btn', tagName: 'BUTTON', innerText: 'Publish', baseY: 1400 });

const syntheticEls = [];
for (let i = 0; i < 150; i++) {
  syntheticEls.push(makeEl({ id: 'syn-' + i, tagName: i % 2 === 0 ? 'BUTTON' : 'A', innerText: 'Synthetic ' + i, baseY: 20 + i * 25 }));
}

const document = {
  title: 'Lane B Bench',
  readyState: 'complete',
  visibilityState: 'visible',
  scrollingElement: { scrollWidth: 1280, scrollHeight: 4000 },
  documentElement: { getBoundingClientRect: () => ({ width: 1280, height: 720 }) },
  body: null,
  getElementById: id => ({ 'aria-chk': ariaChk, 'aria-sw': ariaSw, 'aria-lb': ariaLb, 'offscreen-btn': offscreenBtn }[id] || null),
  querySelectorAll: s => {
    if (s === '#aria-chk') return [ariaChk];
    if (s === '#aria-sw') return [ariaSw];
    if (s === '#aria-lb') return [ariaLb];
    if (s === '#offscreen-btn') return [offscreenBtn];
    if (s.includes('button') || s === '*' || s.includes('a[href]')) return syntheticEls;
    return [ariaChk, ariaSw, ariaLb, offscreenBtn];
  },
  querySelector: s => document.querySelectorAll(s)[0] || null,
};
document.body = makeEl({ tagName: 'BODY', innerText: 'Synthetic body text '.repeat(80), baseY: 0 });
document.body.querySelectorAll = document.querySelectorAll;

function HTMLInputElement() {}
function HTMLTextAreaElement() {}
function HTMLSelectElement() {}
function MouseEvent(type, init) { this.type = type; Object.assign(this, init || {}); }
function KeyboardEvent(type, init) { this.type = type; Object.assign(this, init || {}); }
function Event(type, init) { this.type = type; Object.assign(this, init || {}); }
function InputEvent(type, init) { this.type = type; Object.assign(this, init || {}); }

const context = vm.createContext({
  browser: { runtime: { onMessage: { addListener: fn => { handler = fn; }, removeListener() {} } } },
  document,
  window: { visualViewport: null, scrollTo: () => {}, scrollBy: () => {} },
  location: { href: 'https://bench.invalid/lane-b' },
  innerWidth: 1280,
  innerHeight: 720,
  get scrollX() { return 0; },
  get scrollY() { return scrollY; },
  getComputedStyle: () => ({ display: 'block', visibility: 'visible', opacity: '1' }),
  CSS: { escape: s => s },
  HTMLInputElement,
  HTMLTextAreaElement,
  HTMLSelectElement,
  MouseEvent,
  KeyboardEvent,
  Event,
  InputEvent,
  WeakRef, Map, WeakMap, Set, Promise, setTimeout, clearTimeout,
});

vm.runInContext(fs.readFileSync('extension/page.js', 'utf8'), context);
const run = (op, args) => handler({ type: 'browser-bridge.command', engineVersion: context.__browserBridgePageVersion, op, args });

(async () => {
  let supported = 0;

  let r1 = await run('check', { selector: '#aria-chk', checked: true });
  if (!r1.error) supported++;

  let r2 = await run('check', { selector: '#aria-sw', checked: true });
  if (!r2.error) supported++;

  let r3 = await run('select', { selector: '#aria-lb', value: 'opt2' });
  if (!r3.error) supported++;

  scrollY = 0;
  let r4 = await run('click', { selector: '#offscreen-btn' });
  if (!r4.error) supported++;

  const t0 = performance.now();
  const rRead = await run('read', { maxElements: 150, textLimit: 10000, selectors: false });
  const readMs = performance.now() - t0;

  console.log(JSON.stringify({
    ext_native_supported: supported,
    ext_native_total: 4,
    ext_read_ms: Number(readMs.toFixed(3)),
    ext_read_ok: !rRead.error,
  }));
})().catch(err => {
  console.error(err);
  process.exit(1);
});
"""


def run_lane_b() -> dict:
    proc = subprocess.run(
        ["node", "-e", LANE_B_NODE_SCRIPT],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(proc.stdout.strip().splitlines()[-1])


# ---------------------------------------------------------------------------
# Benchmark Runner
# ---------------------------------------------------------------------------

SCENARIOS = [
    "s1_navigate_read",
    "s2_spa_modal",
    "s3_offscreen_submit",
    "s4_aria_form",
    "s5_e2e_workflow",
    "s6_multitab_read",
]


def run_single_pass(mode: str) -> dict:
    scale = 1.0 if mode == "full" else 0.05
    os.environ["BROWSER_BRIDGE_TOKEN"] = "bench-token-000000000000000000000000"
    broker = SimulatedBroker(latency_scale=scale)
    prev_broker = mcp_server.LOCAL_BROKER
    mcp_server.LOCAL_BROKER = broker
    try:
        driver = AgentDriver(device="pad3-nightly")
        per_scenario = {}
        for name in SCENARIOS:
            broker.reset_scenario(name)
            driver.reset_counters()
            t0 = time.monotonic()
            if name == "s1_navigate_read":
                passed = driver.run_s1_navigate_read()
            elif name == "s2_spa_modal":
                passed = driver.run_s2_spa_modal(broker)
            elif name == "s3_offscreen_submit":
                passed = driver.run_s3_offscreen_submit(broker)
            elif name == "s4_aria_form":
                passed = driver.run_s4_aria_form(broker)
            elif name == "s5_e2e_workflow":
                passed = driver.run_s5_e2e_workflow(broker)
            elif name == "s6_multitab_read":
                passed = driver.run_s6_multitab_read()
            else:
                passed = False
            wall_ms = round((time.monotonic() - t0) * 1000.0, 2)
            per_scenario[name] = {
                "llm_turns": driver.llm_turns,
                "mcp_calls": driver.mcp_calls,
                "broker_rtts": broker.broker_rtts,
                "payload_bytes": driver.payload_bytes,
                "wall_ms": wall_ms,
                "passed": bool(passed),
            }
    finally:
        mcp_server.LOCAL_BROKER = prev_broker

    lane_b = run_lane_b()
    total_llm_turns = sum(s["llm_turns"] for s in per_scenario.values())
    total_mcp_calls = sum(s["mcp_calls"] for s in per_scenario.values())
    total_broker_rtts = sum(s["broker_rtts"] for s in per_scenario.values())
    total_payload_bytes = sum(s["payload_bytes"] for s in per_scenario.values())
    total_payload_kb = round(total_payload_bytes / 1024.0, 3)
    total_wall_ms = round(sum(s["wall_ms"] for s in per_scenario.values()), 2)
    all_passed = all(s["passed"] for s in per_scenario.values()) and lane_b.get("ext_read_ok", False)

    composite_score = round(
        total_llm_turns * 10.0
        + total_wall_ms / 50.0
        + total_broker_rtts * 2.0
        + total_payload_kb * 0.5,
        2,
    )

    return {
        "mode": mode,
        "latency_scale": scale,
        "scenarios": per_scenario,
        "total_llm_turns": total_llm_turns,
        "total_mcp_calls": total_mcp_calls,
        "total_broker_rtts": total_broker_rtts,
        "total_payload_kb": total_payload_kb,
        "total_wall_ms": total_wall_ms,
        "all_passed": all_passed,
        "ext_native_score": f"{lane_b['ext_native_supported']}/{lane_b['ext_native_total']}",
        "ext_native_supported": lane_b["ext_native_supported"],
        "ext_read_ms": lane_b["ext_read_ms"],
        "composite_score": composite_score,
    }


def _mad(values: list) -> float:
    med = statistics.median(values)
    return statistics.median([abs(v - med) for v in values])


def main() -> int:
    parser = argparse.ArgumentParser(description="Immutable benchmark for android-browser-bridge")
    parser.add_argument("--mode", choices=["full", "yardstick"], default="yardstick")
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--json", action="store_true", help="Print machine-readable JSON summary")
    args = parser.parse_args()

    runs = [run_single_pass(args.mode) for _ in range(max(1, args.runs))]
    scores = [r["composite_score"] for r in runs]
    walls = [r["total_wall_ms"] for r in runs]
    ext_reads = [r["ext_read_ms"] for r in runs]

    # Use median run for structural counts (deterministic across runs)
    rep = sorted(runs, key=lambda r: r["composite_score"])[len(runs) // 2]
    summary = {
        **rep,
        "runs": len(runs),
        "median_composite_score": round(statistics.median(scores), 2),
        "mad_composite_score": round(_mad(scores), 3),
        "median_wall_ms": round(statistics.median(walls), 2),
        "mad_wall_ms": round(_mad(walls), 3),
        "median_ext_read_ms": round(statistics.median(ext_reads), 3),
        "mad_ext_read_ms": round(_mad(ext_reads), 3),
        "all_runs_passed": all(r["all_passed"] for r in runs),
    }

    if args.json:
        print(json.dumps(summary, indent=2))
    else:
        print(f"Mode: {args.mode} (runs={len(runs)}, all_passed={summary['all_runs_passed']})")
        print(f"{'Scenario':<22} {'Turns':>5} {'Calls':>5} {'RTTs':>5} {'Bytes':>8} {'Wall(ms)':>10} {'Pass':>5}")
        for name, s in rep["scenarios"].items():
            print(f"{name:<22} {s['llm_turns']:>5} {s['mcp_calls']:>5} {s['broker_rtts']:>5} {s['payload_bytes']:>8} {s['wall_ms']:>10.2f} {str(s['passed']):>5}")
        print("-" * 68)
        print(
            f"TOTALS: turns={rep['total_llm_turns']} calls={rep['total_mcp_calls']} "
            f"rtts={rep['total_broker_rtts']} payload_kb={rep['total_payload_kb']:.3f} "
            f"wall_ms={summary['median_wall_ms']:.2f} (MAD={summary['mad_wall_ms']:.3f})"
        )
        print(
            f"LANE B: ext_native_score={rep['ext_native_score']} "
            f"ext_read_ms={summary['median_ext_read_ms']:.3f}"
        )
        print(
            f"COMPOSITE SCORE (lower is better): {summary['median_composite_score']:.2f} "
            f"(MAD={summary['mad_composite_score']:.3f})"
        )
    return 0 if summary["all_runs_passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
