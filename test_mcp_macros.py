import json
import os
import unittest
from unittest.mock import patch

import mcp_server
from mcp_server import handle, request_lane


class _FakeBroker:
    def __init__(self):
        self.calls = []
        self.modal_open = False
        self.aria_checked = False
        self.aria_selected = None
        self.offscreen_scrolled = False
        self.url = "https://example.test/start"

    def handle(self, path, data):
        if path != "/api/execute":
            raise AssertionError(f"Unexpected path {path}")
        op = data["op"]
        args = dict(data.get("args") or {})
        self.calls.append((op, args))
        try:
            res = self._dispatch(op, args)
            return {"state": "done", "result": res}
        except RuntimeError as err:
            return {"state": "done", "error": str(err)}

    def _dispatch(self, op, args):

        if op == "batch":
            results = []
            for step in args.get("steps") or []:
                sargs = {**({"tabId": args["tabId"]} if "tabId" in args else {}), **(step.get("args") or {})}
                results.append({"op": step["op"], "result": self._dispatch(step["op"], sargs)})
            return {"results": results, "completed": len(results)}
        if op == "tabs":
            return {"tabs": [{"id": 1, "url": self.url}, {"id": 2, "url": "https://example.test/two"}]}
        if op == "open":
            self.url = args["url"]
            return {"id": 7, "tabId": 7, "url": self.url, "readyState": "complete", "pageSettle": {"stable": True}}
        if op == "navigate":
            self.url = args["url"]
            return {"url": self.url, "readyState": "complete", "pageSettle": {"stable": True}}
        if op == "read":
            tid = args.get("tabId", 1)
            els = [
                {"ref": "r1", "tag": "input", "type": "text", "name": "Title", "visible": True},
                {"ref": "r2", "tag": "button", "name": "Save", "visible": True},
                {"ref": "r3", "tag": "div", "role": "checkbox", "name": "Agree", "visible": True},
                {"ref": "r4", "tag": "div", "role": "listbox", "name": "Role", "visible": True},
            ]
            if self.modal_open:
                els.append({"ref": "r5", "tag": "button", "name": "Confirm", "selector": "#confirm-modal", "visible": True})
            return {
                "tabId": tid,
                "url": f"https://example.test/tab-{tid}" if tid != 1 and self.url == "https://example.test/start" else self.url,
                "title": f"Tab {tid}",
                "documentId": f"doc-{tid}",
                "readyState": "complete",
                "text": f"Body for tab {tid}",
                "elements": els,
            }
        if op == "locate":
            if args.get("role") == "option":
                return {"elements": [{"ref": "opt1", "name": "Editor", "selector": "#opt-editor"}]}
            if args.get("name") == "Confirm":
                return {"elements": [{"ref": "r5", "name": "Confirm", "selector": "#confirm-modal"}]}
            return {"elements": []}
        if op == "scroll":
            self.offscreen_scrolled = True
            return {"ok": True}
        if op == "click":
            if args.get("selector") == "#offscreen" and not self.offscreen_scrolled:
                raise RuntimeError("NOT_VISIBLE: Element does not intersect the rendered viewport")
            if args.get("selector") == "#open-modal":
                self.modal_open = True
            if args.get("selector") == "#aria-chk":
                self.aria_checked = True
            if args.get("ref") == "opt1":
                self.aria_selected = "editor"
            return {"ok": True, "pageSettle": {"stable": True}}
        if op == "fill":
            return {"ok": True, "value": args.get("value", "")}
        if op == "check":
            if args.get("selector") == "#aria-chk":
                raise RuntimeError("INVALID_TARGET: check requires checkbox or radio")
            return {"checked": bool(args.get("checked", True))}
        if op == "select":
            if args.get("selector") == "#aria-lb":
                raise RuntimeError("INVALID_TARGET: select requires a select element")
            return {"values": [args.get("value", "")]}
        if op == "wait":
            return {"ok": True}
        if op == "reload":
            return {"ok": True, "readyState": "complete"}
        raise AssertionError(f"Unhandled op {op}")


def _call(name, arguments):
    resp = handle({"method": "tools/call", "params": {"name": name, "arguments": arguments}})
    return bool(resp.get("isError")), json.loads(resp["content"][0]["text"])


class MacroAndDispatchTests(unittest.TestCase):
    def setUp(self):
        mcp_server._UNSUPPORTED_WAIT_FOR_SETTLE.clear()
        self.broker = _FakeBroker()
        self.env = patch.dict(os.environ, {"BROWSER_BRIDGE_TOKEN": "test-token"})
        self.env.start()
        self.broker_patch = patch.object(mcp_server, "LOCAL_BROKER", self.broker)
        self.broker_patch.start()

    def tearDown(self):
        self.broker_patch.stop()
        self.env.stop()
        mcp_server._UNSUPPORTED_WAIT_FOR_SETTLE.clear()

    def test_request_lane_routes_browser_macro_to_action(self):
        self.assertEqual(
            request_lane({"method": "tools/call", "params": {"name": "browser_macro", "arguments": {"device": "d", "macro": "read_tabs"}}}),
            "action",
        )

    def test_open_and_read_and_navigate_and_read(self):
        err, res = _call("browser_macro", {"device": "d1", "macro": "open_and_read", "args": {"url": "https://example.test/one"}})
        self.assertFalse(err)
        self.assertEqual(res["tabId"], 7)
        self.assertEqual(res["url"], "https://example.test/one")
        self.assertTrue(res["snapshotId"])
        open_call = next(a for op, a in self.broker.calls if op == "open")
        self.assertTrue(open_call["waitForSettle"])

        err, res2 = _call("browser_macro", {"device": "d1", "macro": "navigate_and_read", "args": {"tabId": 1, "url": "https://example.test/two"}})
        self.assertFalse(err)
        self.assertEqual(res2["url"], "https://example.test/two")
        self.assertTrue(res2["snapshotId"])

    def test_click_and_confirm_modal_with_name_lookup(self):
        err, res = _call("browser_macro", {
            "device": "d1", "macro": "click_and_confirm_modal",
            "args": {"tabId": 1, "triggerSelector": "#open-modal", "confirmName": "Confirm"},
        })
        self.assertFalse(err)
        self.assertTrue(res["ok"])
        self.assertTrue(self.broker.modal_open)
        self.assertIn(("locate", {"tabId": 1, "name": "Confirm", "maxElements": 5}), self.broker.calls)

    def test_click_and_wait_and_act_and_observe_delta(self):
        _, nav = _call("browser_macro", {"device": "d1", "macro": "navigate_and_read", "args": {"tabId": 1, "url": "https://example.test/app"}})
        snap = nav["snapshotId"]
        err, obs = _call("browser_macro", {
            "device": "d1", "macro": "click_and_wait",
            "args": {"tabId": 1, "selector": "#open-modal", "waitForSelector": "#confirm-modal", "snapshotId": snap},
        })
        self.assertFalse(err)
        self.assertIn(obs["mode"], ("delta", "full"))
        self.assertTrue(obs["snapshotId"])

        err, act = _call("browser_macro", {
            "device": "d1", "macro": "act_and_observe",
            "args": {"tabId": 1, "actions": [{"op": "fill", "args": {"selector": "#t", "value": "hi"}}], "snapshotId": obs["snapshotId"]},
        })
        self.assertFalse(err)
        self.assertTrue(act["ok"])
        self.assertIn("observation", act)

    def test_choose_option_and_fill_form_with_aria_and_scroll(self):
        err, res = _call("browser_macro", {
            "device": "d1", "macro": "choose_option",
            "args": {"tabId": 1, "selector": "#aria-lb", "value": "Editor"},
        })
        self.assertFalse(err)
        self.assertEqual(self.broker.aria_selected, "editor")

        self.broker.aria_checked = False
        self.broker.aria_selected = None
        self.broker.offscreen_scrolled = False
        err, form = _call("browser_macro", {
            "device": "d1", "macro": "fill_form",
            "args": {
                "tabId": 1,
                "fields": [
                    {"selector": "#title", "value": "Hello"},
                    {"selector": "#aria-chk", "checked": True},
                    {"selector": "#aria-lb", "values": ["Editor"]},
                ],
                "submit": {"selector": "#offscreen"},
                "observeAfter": True,
            },
        })
        self.assertFalse(err)
        self.assertTrue(form["ok"])
        self.assertTrue(self.broker.aria_checked)
        self.assertEqual(self.broker.aria_selected, "editor")
        self.assertTrue(self.broker.offscreen_scrolled)
        self.assertIn("observation", form)

    def test_read_tabs_parallel(self):
        err, res = _call("browser_macro", {"device": "d1", "macro": "read_tabs", "args": {"textLimit": 200, "maxElements": 5}})
        self.assertFalse(err)
        self.assertEqual(len(res["tabs"]), 2)
        self.assertEqual({t["tabId"] for t in res["tabs"]}, {1, 2})

    def test_auto_scroll_stripped_and_honors_false(self):
        err, _ = _call("browser_command", {"device": "d1", "op": "click", "args": {"tabId": 1, "selector": "#offscreen", "autoScroll": True}})
        self.assertFalse(err)
        click_calls = [a for op, a in self.broker.calls if op == "click"]
        self.assertTrue(all("autoScroll" not in a for a in click_calls))
        self.assertTrue(all(a.get("waitForSettle") is True for a in click_calls))

        self.broker.offscreen_scrolled = False
        err, _ = _call("browser_command", {"device": "d1", "op": "click", "args": {"tabId": 1, "selector": "#offscreen", "autoScroll": False}})
        self.assertTrue(err)

    def test_explicit_wait_for_settle_false_is_preserved(self):
        err, _ = _call("browser_command", {"device": "d1", "op": "click", "args": {"tabId": 1, "selector": "#ok", "waitForSettle": False}})
        self.assertFalse(err)
        click_call = next(a for op, a in self.broker.calls if op == "click")
        self.assertIs(click_call["waitForSettle"], False)

    def test_batch_defaults_wait_for_settle_on_intermediate_navigation(self):
        err, _ = _call("browser_command", {
            "device": "d1", "op": "batch",
            "args": {"tabId": 1, "steps": [
                {"op": "navigate", "args": {"url": "https://example.test/next"}},
                {"op": "read", "args": {"maxElements": 5}},
            ]},
        })
        self.assertFalse(err)
        batch_call = next(a for op, a in self.broker.calls if op == "batch")
        nav_step = batch_call["steps"][0]["args"]
        self.assertTrue(nav_step.get("waitForSettle"))
        self.assertEqual(nav_step.get("waitUntil"), "complete")

    def test_macro_validation_errors(self):
        err, _ = _call("browser_macro", {"device": "d1", "macro": "unknown_macro", "args": {}})
        self.assertTrue(err)
        err, _ = _call("browser_macro", {"device": "d1", "macro": "navigate_and_read", "args": {"url": "https://example.test"}})
        self.assertTrue(err)

    def test_legacy_105_broker_strips_and_caches_wait_for_settle_and_maps_auto_activate(self):
        class _Legacy105Broker(_FakeBroker):
            def _dispatch(self, op, args):
                if "waitForSettle" in args:
                    raise RuntimeError("INVALID_ARGUMENT: args: unknown field")
                if op == "open" and "autoActivate" in args:
                    raise RuntimeError("INVALID_ARGUMENT: args: unknown field")
                res = super()._dispatch(op, args)
                if isinstance(res, dict):
                    res.pop("pageSettle", None)
                return res

        legacy = _Legacy105Broker()
        with patch.object(mcp_server, "LOCAL_BROKER", legacy):
            err, res = _call("browser_macro", {
                "device": "d1",
                "macro": "open_and_read",
                "args": {"url": "https://example.test/legacy"},
            })
            self.assertFalse(err)
            self.assertEqual(res["tabId"], 7)
            self.assertEqual(res["url"], "https://example.test/legacy")

            open_calls = [a for op, a in legacy.calls if op == "open"]
            self.assertEqual(len(open_calls), 2)
            self.assertTrue(open_calls[0].get("waitForSettle"))
            self.assertNotIn("waitForSettle", open_calls[1])
            self.assertEqual(len(mcp_server._UNSUPPORTED_WAIT_FOR_SETTLE), 1)

            err, click_res = _call("browser_command", {
                "device": "d1",
                "op": "click",
                "args": {"tabId": 7, "selector": "#ok"},
            })
            self.assertFalse(err)
            self.assertTrue(click_res["ok"])
            click_calls = [a for op, a in legacy.calls if op == "click"]
            self.assertEqual(len(click_calls), 1)
            self.assertNotIn("waitForSettle", click_calls[0])

            err, _ = _call("browser_command", {
                "device": "d1",
                "op": "open",
                "args": {"url": "https://example.test/bg", "autoActivate": False},
            })
            self.assertFalse(err)
            bg_open_calls = [a for op, a in legacy.calls if op == "open" and a.get("url") == "https://example.test/bg"]
            self.assertEqual(len(bg_open_calls), 2)
            self.assertNotIn("waitForSettle", bg_open_calls[0])
            self.assertNotIn("autoActivate", bg_open_calls[1])
            self.assertIs(bg_open_calls[1].get("active"), False)

    def test_execute_navigation_retries_without_wait_for_settle_directly(self):
        from browser_navigation import execute_navigation

        seen = []

        def raw_dispatch(op, args):
            seen.append((op, dict(args)))
            if "waitForSettle" in args:
                raise RuntimeError("INVALID_ARGUMENT: args: unknown field")
            return {"id": 9, "url": args["url"], "readyState": "complete"}

        res = execute_navigation(raw_dispatch, "open", {"url": "https://example.test/direct", "waitUntil": "complete"})
        self.assertEqual(res["id"], 9)
        self.assertEqual(len(seen), 2)
        self.assertTrue(seen[0][1].get("waitForSettle"))
        self.assertNotIn("waitForSettle", seen[1][1])
