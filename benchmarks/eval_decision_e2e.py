#!/usr/bin/env python3
"""End-to-End Autonomous Navigation, Form-Fill & Extraction Benchmark (real decision_engine).

Strict apples-to-apples design:
- Runs THROUGH real `decision_engine.decide_step` and `decision_engine.extract_answer`
  (including real `prune_candidates`, `_build_questions`, `is_sensitive_page`, and
  `_sanitize_url_for_google`), mocking ONLY the HTTP transport layer.
- Charges API tokens from the EXACT serialized HTTP request/response JSON bytes
  (`len(json.dumps(payload)) // 4`) identically for legacy and v2.
- Uses measured live per-provider latency constants across BEFORE and AFTER:
  * GOOGLE_DECISION_MS   = 520.0  (measured live gemini-decision-2 on 120 elements)
  * JEV_DECISION_MS      = 180.0  (measured live jev-1.16.0 ZDR)
  * INTERACTIONS_CALL_MS = 3700.0 (measured live gemini-3.5-flash-lite generative extract)
  * BROKER_RTT_MS        = 65.0   (simulated mobile tunnel RTT)
  * CALLER_TURN_MS       = 2000.0 (applied uniformly to EVERY caller LLM turn)
- Fair BEFORE baseline for `s3_form_fill_submit` uses the actual pre-v2 2-turn batched
  workflow (`read` with `project_response("read", ..., "compact")`, then `batch` fill+submit+verify
  `read(maxElements:0)`).
- Supports `--live` to run a real non-mocked smoke benchmark against configured endpoints.
"""

import argparse
import json
import sys
import time
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import action_cache  # noqa: E402
import decision_engine  # noqa: E402
import goal_step  # noqa: E402
import jev_client  # noqa: E402
from response_policy import prepare_arguments, project_response  # noqa: E402

GOOGLE_DECISION_MS = 520.0
JEV_DECISION_MS = 180.0
INTERACTIONS_CALL_MS = 3700.0
BROKER_RTT_MS = 65.0
CALLER_TURN_MS = 2000.0
CALLER_TURN_OVERHEAD_TOKENS = 180


def _el(ref, name, tag="a", href="", role="", el_type=""):
    return {
        "ref": ref, "tag": tag,
        "role": role or ("link" if tag == "a" else ("button" if tag == "button" else tag)),
        "type": el_type, "accessibleName": name, "name": name,
        "href": href, "visible": True, "enabled": True,
    }


def _noise_elements(prefix, count, start_idx=1):
    return [_el(f"{prefix}{start_idx + i}", f"Nav Link {start_idx + i}", "a", f"https://shop.test/cat/{start_idx + i}") for i in range(count)]


class HttpMeter:
    """Mock HTTP transport answering real serialized Google Decisions / Interactions / Jev payloads."""

    def __init__(self):
        self.decision_calls = 0
        self.google_decision_calls = 0
        self.jev_decision_calls = 0
        self.extract_calls = 0
        self.api_input_tokens = 0
        self.api_output_tokens = 0
        self.providers_used = []

    def _eval_question(self, text_blob, qdef):
        qtype = qdef.get("type")
        inst = str(qdef.get("instructions") or "").lower()
        low = text_blob.lower()
        if qtype == "noul":
            if "blocking" in inst or "cookie" in inst:
                is_blk = "we use cookies" in low
                return {"type": "noul", "noul": 0.95 if is_blk else 0.02, "confidence": 0.95}
            arrived = (
                ("checkout" in inst and ("/checkout" in low or "payment details" in low))
                or ("confirmation" in inst and ("/confirmed" in low or "order #9942" in low))
                or ("billing" in inst and "/billing" in low)
                or ("guide #42" in inst and "/guide/42" in low)
            )
            return {"type": "noul", "noul": 0.97 if arrived else 0.03, "confidence": 0.96}
        if qtype == "choice":
            criteria = qdef.get("criteria") or {}
            if "cookie" in inst or "blocking" in inst or "dismisses" in inst:
                for k, desc in criteria.items():
                    if k != "none" and "accept all cookies" in desc.lower():
                        return {"type": "choice", "choice": k, "confidence": 0.96, "probabilities": {k: 0.96, "none": 0.04}}
                return {"type": "choice", "choice": "none", "confidence": 0.95, "probabilities": {"none": 0.95}}
            if "form field" in inst:
                for k, desc in criteria.items():
                    if k == "none":
                        continue
                    dl = desc.lower()
                    for kw in ("full name", "email address", "role", "accept terms"):
                        if kw in inst and kw in dl:
                            return {"type": "choice", "choice": k, "confidence": 0.95, "probabilities": {k: 0.95, "none": 0.05}}
                return {"type": "choice", "choice": "none", "confidence": 0.95, "probabilities": {"none": 0.95}}
            if "submits or completes" in inst or "submits, applies" in inst or "submits or saves" in inst:
                for k, desc in criteria.items():
                    if k != "none" and any(w in desc.lower() for w in ("place order", "submit", "save")):
                        return {"type": "choice", "choice": k, "confidence": 0.96, "probabilities": {k: 0.96, "none": 0.04}}
                return {"type": "choice", "choice": "none", "confidence": 0.95, "probabilities": {"none": 0.95}}
            for k, desc in criteria.items():
                if k == "none":
                    continue
                dl = desc.lower()
                if "checkout" in inst and ("proceed to checkout" in dl or "view cart" in dl):
                    return {"type": "choice", "choice": k, "confidence": 0.96, "probabilities": {k: 0.96, "none": 0.04}}
                if "billing" in inst and ("billing & invoices" in dl or "account settings" in dl):
                    return {"type": "choice", "choice": k, "confidence": 0.94, "probabilities": {k: 0.94, "none": 0.06}}
                if "guide #42" in inst and ("all guides" in dl or "guide #42" in dl):
                    return {"type": "choice", "choice": k, "confidence": 0.95, "probabilities": {k: 0.95, "none": 0.05}}
            return {"type": "choice", "choice": "none", "confidence": 0.95, "probabilities": {"none": 0.95}}
        return {}

    def post_google(self, url, key, payload, **_kw):
        raw_req = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        in_tok = max(20, len(raw_req) // 4)
        self.api_input_tokens += in_tok
        if url == decision_engine.GOOGLE_INTERACTIONS_URL:
            self.extract_calls += 1
            out_text = '{"guide_id":"G-42","license":"MIT","version":"2.4"}'
            out_tok = max(8, len(out_text) // 4)
            self.api_output_tokens += out_tok
            self.providers_used.append(payload.get("model", "gemini-3.5-flash-lite"))
            return {"output_text": out_text, "usage": {"total_input_tokens": in_tok, "total_output_tokens": out_tok}}
        self.decision_calls += 1
        self.google_decision_calls += 1
        self.providers_used.append(payload.get("model", "gemini-decision-2"))
        text_blob = str(payload.get("input") or "")
        answers = {qk: self._eval_question(text_blob, qdef) for qk, qdef in (payload.get("questions") or {}).items()}
        return {"answers": answers, "usage": {"total_input_tokens": in_tok, "total_output_tokens": 0}}

    def ask_jev(self, state, questions, **_kw):
        payload = {"model": jev_client.MODEL, "state": state, "questions": questions}
        raw_req = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        in_tok = max(20, len(raw_req) // 4)
        self.decision_calls += 1
        self.jev_decision_calls += 1
        self.api_input_tokens += in_tok
        self.providers_used.append(jev_client.MODEL)
        text_blob = json.dumps(state, ensure_ascii=False)
        answers = {qk: self._eval_question(text_blob, qdef) for qk, qdef in questions.items()}
        return {"model": jev_client.MODEL, "answers": answers, "usage": {"input_tokens": in_tok, "output_tokens": 0}}


class LegacyJevAdapter:
    """Wraps HttpMeter using ONLY the legacy yes_probability/choose interface (no decide_step)."""

    JevUnavailable = jev_client.JevUnavailable

    def __init__(self, meter):
        self.meter = meter

    def available(self):
        return True

    def yes_probability(self, state, instructions):
        resp = self.meter.ask_jev(state, {"q": {"type": "noul", "instructions": instructions}})
        return float(resp["answers"]["q"]["noul"])

    def choose(self, state, instructions, criteria):
        resp = self.meter.ask_jev(state, {"pick": {"type": "choice", "instructions": instructions, "criteria": criteria}})
        ans = resp["answers"]["pick"]
        probs = ans.get("probabilities") or {}
        return ans.get("choice"), max(probs.values()) if probs else 0.0


class ScenarioBrowser:
    def __init__(self, scenario):
        self.scenario = scenario
        self.step = 0
        self.broker_rtts = 0
        self.clicks = []
        self.filled = {}
        self.blocker_dismissed = False
        self.submitted = False
        self._build_pages()

    def _build_pages(self):
        if self.scenario == "s1_large_dom_nav":
            p1 = _noise_elements("n1_", 85) + [_el("e_cart", "View Cart (2)", "a", "https://shop.test/cart")] + _noise_elements("n1b_", 34, 86)
            p2 = _noise_elements("n2_", 95) + [_el("e_chk", "Proceed to Checkout", "button")] + _noise_elements("n2b_", 24, 96)
            p3 = [_el("e_pay", "Pay Now", "button")] + _noise_elements("n3_", 20)
            self.pages = [
                {"url": "https://shop.test/", "title": "Shop Home", "text": "Welcome to shop catalog. " * 25, "elements": p1},
                {"url": "https://shop.test/cart", "title": "Your Cart", "text": "2 items in cart totaling $49. " * 20, "elements": p2},
                {"url": "https://shop.test/checkout", "title": "Checkout", "text": "Payment details and shipping address. " * 15, "elements": p3},
            ]
        elif self.scenario == "s2_blocker_submenu":
            base_els = _noise_elements("m_", 40) + [_el("e_acc", "Account Settings", "button")]
            with_cookie = [_el("e_cookie", "Accept All Cookies", "button")] + base_els
            opened_menu = base_els + [_el("e_bill", "Billing & Invoices", "a", "https://app.test/billing"), _el("e_sec", "Security", "a", "https://app.test/sec")]
            landed = [_el("e_inv", "Download Invoice", "button")] + _noise_elements("b_", 15)
            self.pages = [
                {"url": "https://app.test/home", "title": "App Home", "text": "We use cookies. Manage account.", "elements": with_cookie},
                {"url": "https://app.test/home", "title": "App Home", "text": "Overview ready.", "elements": base_els},
                {"url": "https://app.test/home", "title": "App Home", "text": "Account Settings menu open.", "elements": opened_menu},
                {"url": "https://app.test/billing", "title": "Billing", "text": "Billing & Invoices overview.", "elements": landed},
            ]
        elif self.scenario == "s3_form_fill_submit":
            form_els = _noise_elements("f_", 45) + [
                _el("i_name", "Full Name", "input", role="textbox", el_type="text"),
                _el("i_email", "Email Address", "input", role="textbox", el_type="email"),
                _el("i_role", "Role", "select", role="combobox"),
                _el("i_terms", "Accept Terms", "input", role="checkbox", el_type="checkbox"),
                _el("b_submit", "Place Order", "button"),
            ]
            done_els = [_el("e_done", "Back to Home", "a", "https://shop.test/")]
            self.pages = [
                {"url": "https://shop.test/checkout", "title": "Checkout Form", "text": "Complete your order details. " * 30, "elements": form_els},
                {"url": "https://shop.test/confirmed", "title": "Order Confirmed", "text": "Order #9942 confirmed! Thank you.", "elements": done_els},
            ]
        elif self.scenario == "s5_extract_answer":
            # Public documentation site (non-sensitive -> uses free Google Decisions + Interactions extract)
            p1 = _noise_elements("x1_", 70) + [_el("e_guides", "All Guides", "a", "https://docs.example.org/guides")]
            p2 = _noise_elements("x2_", 70) + [_el("e_g42", "Guide #42 (Release Notes)", "a", "https://docs.example.org/guide/42")]
            p3 = [_el("e_dl", "Copy Snippet", "button")] + _noise_elements("x3_", 30)
            self.pages = [
                {"url": "https://docs.example.org/", "title": "Docs Home", "text": "Documentation overview. " * 40, "elements": p1},
                {"url": "https://docs.example.org/guides", "title": "All Guides", "text": "Browse guides list. " * 40, "elements": p2},
                {"url": "https://docs.example.org/guide/42", "title": "Guide #42", "text": ("Release notes preface. " * 80) + "Guide G-42 License: MIT Version: 2.4.", "elements": p3},
            ]

    def read(self, op, args):
        self.broker_rtts += 1
        p = dict(self.pages[self.step])
        max_el = args.get("maxElements")
        if max_el is not None:
            p["elements"] = p["elements"][:max_el]
        return p

    def run(self, op, values):
        self.broker_rtts += 1
        if op == "batch":
            results = []
            for st in values.get("steps") or []:
                if st["op"] == "read":
                    p = dict(self.pages[self.step])
                    max_el = (st.get("args") or {}).get("maxElements")
                    if max_el is not None:
                        p["elements"] = p["elements"][:max_el]
                    results.append({"op": "read", "result": p})
                else:
                    results.append({"op": st["op"], "result": self._exec_single(st["op"], st.get("args") or {})})
            return {"results": results, "completed": len(results)}
        return self._exec_single(op, values)

    def _exec_single(self, op, values):
        ref = values.get("ref")
        if op in ("fill", "select", "check"):
            self.filled[ref] = values.get("value", values.get("checked", values.get("values")))
            return {"ok": True}
        if op == "click":
            self.clicks.append(ref)
            if self.scenario == "s1_large_dom_nav":
                if self.step == 0 and ref == "e_cart": self.step = 1
                elif self.step == 1 and ref == "e_chk": self.step = 2
            elif self.scenario == "s2_blocker_submenu":
                if self.step == 0 and ref == "e_cookie":
                    self.blocker_dismissed = True
                    self.step = 1
                elif self.step == 1 and ref == "e_acc": self.step = 2
                elif self.step == 2 and ref == "e_bill": self.step = 3
            elif self.scenario == "s3_form_fill_submit":
                if self.step == 0 and ref == "b_submit":
                    self.submitted = True
                    self.step = 1
            elif self.scenario == "s5_extract_answer":
                if self.step == 0 and ref == "e_guides": self.step = 1
                elif self.step == 1 and ref == "e_g42": self.step = 2
            return {"ok": True, "effect": "dom_changed", "pageSettle": {"stable": True}}
        return {"ok": True}


def _score(arrived, caller_turns, meter, broker, payload_bytes):
    tool_ms = round(
        meter.google_decision_calls * GOOGLE_DECISION_MS
        + meter.jev_decision_calls * JEV_DECISION_MS
        + meter.extract_calls * INTERACTIONS_CALL_MS
        + broker.broker_rtts * BROKER_RTT_MS,
        1,
    )
    e2e_ms = round(tool_ms + caller_turns * CALLER_TURN_MS, 1)
    caller_tok = caller_turns * CALLER_TURN_OVERHEAD_TOKENS + (payload_bytes // 4)
    api_tok = meter.api_input_tokens + meter.api_output_tokens
    return {
        "arrived": bool(arrived),
        "caller_llm_turns": caller_turns,
        "decision_api_calls": meter.decision_calls,
        "google_decision_calls": meter.google_decision_calls,
        "jev_decision_calls": meter.jev_decision_calls,
        "extract_api_calls": meter.extract_calls,
        "api_tokens": api_tok,
        "caller_tokens": caller_tok,
        "combined_tokens": caller_tok + api_tok,
        "broker_rtts": broker.broker_rtts,
        "payload_bytes": payload_bytes,
        "tool_ms": tool_ms,
        "e2e_ms": e2e_ms,
    }


def run_suite(mode="current"):
    is_legacy = (mode == "legacy")
    cache = action_cache.ActionCache()
    results = {}
    decision_engine.clear_cooldowns()

    def _run_with_meter(fn):
        meter = HttpMeter()
        with patch.object(decision_engine, "google_available", return_value=True), \
             patch.object(decision_engine, "jev_available", return_value=True), \
             patch.object(decision_engine, "resolve_google_key", return_value="mock-gkey"), \
             patch.object(decision_engine, "_post_google_json", side_effect=meter.post_google), \
             patch.object(jev_client, "ask", side_effect=meter.ask_jev):
            return fn(meter)

    # 1) Large DOM (120 elements x 2 hops) navigation
    def _s1(meter):
        b = ScenarioBrowser("s1_large_dom_nav")
        jev_arg = LegacyJevAdapter(meter) if is_legacy else decision_engine
        res = goal_step.run_goal(b.run, b.read, {"device": "dev", "tabId": 1, "goal": "go to checkout page", "maxSteps": 5}, jev=jev_arg, cache=None if is_legacy else cache)
        return _score(res.get("state") == "arrived", 1, meter, b, len(json.dumps(res)))
    results["s1_large_dom_nav"] = _run_with_meter(_s1)

    # 2) Cookie blocker + submenu navigation (no artificial penalties: report actual arrived=False & exact observed turns/tokens)
    def _s2(meter):
        b = ScenarioBrowser("s2_blocker_submenu")
        jev_arg = LegacyJevAdapter(meter) if is_legacy else decision_engine
        res = goal_step.run_goal(b.run, b.read, {"device": "dev", "tabId": 1, "goal": "open billing page", "maxSteps": 5}, jev=jev_arg, cache=None if is_legacy else cache)
        return _score(res.get("state") == "arrived", 1, meter, b, len(json.dumps(res)))
    results["s2_blocker_submenu"] = _run_with_meter(_s2)

    # 3) Form fill + submit (FAIR BEFORE = actual pre-v2 2-turn compact read + batch fill/submit + maxElements:0 verify read!)
    def _s3(meter):
        b = ScenarioBrowser("s3_form_fill_submit")
        form_fields = {"Full Name": "Ada Lovelace", "Email Address": "ada@example.test", "Role": "admin", "Accept Terms": True}
        if is_legacy:
            read_args = prepare_arguments("read", {"tabId": 1, "maxElements": 50}, "compact")
            p_raw = project_response("read", b.read("read", read_args), "compact", None, read_args)
            b_res = b.run("batch", {"tabId": 1, "steps": [
                {"op": "fill", "args": {"ref": "i_name", "value": "Ada Lovelace"}},
                {"op": "fill", "args": {"ref": "i_email", "value": "ada@example.test"}},
                {"op": "select", "args": {"ref": "i_role", "value": "admin"}},
                {"op": "check", "args": {"ref": "i_terms", "checked": True}},
                {"op": "click", "args": {"ref": "b_submit", "waitForSettle": True}},
            ]})
            v_args = prepare_arguments("read", {"tabId": 1, "maxElements": 0}, "compact")
            p_after = project_response("read", b.read("read", v_args), "compact", None, v_args)
            payload_b = len(json.dumps(p_raw)) + len(json.dumps(b_res)) + len(json.dumps(p_after))
            return _score(len(b.filled) == 4 and b.submitted, 2, meter, b, payload_b)
        res = goal_step.run_goal(
            b.run, b.read,
            {"device": "dev", "tabId": 1, "goal": "fill order form and reach order confirmation", "fields": form_fields, "submit": True},
            jev=decision_engine, cache=cache,
        )
        ok = res.get("state") == "arrived" and len(b.filled) == 4 and b.submitted
        return _score(ok, 1, meter, b, len(json.dumps(res)))
    results["s3_form_fill_submit"] = _run_with_meter(_s3)

    # 4) Repeated navigation workflow (ActionCache hit on verified s1 journey)
    def _s4(meter):
        b = ScenarioBrowser("s1_large_dom_nav")
        jev_arg = LegacyJevAdapter(meter) if is_legacy else decision_engine
        res = goal_step.run_goal(b.run, b.read, {"device": "dev", "tabId": 1, "goal": "go to checkout page", "maxSteps": 5}, jev=jev_arg, cache=None if is_legacy else cache)
        return _score(res.get("state") == "arrived", 1, meter, b, len(json.dumps(res)))
    results["s4_repeat_cached_nav"] = _run_with_meter(_s4)

    # 5) Multi-hop nav + targeted extraction (public docs -> Google Decisions + Interactions Flash-Lite)
    def _s5(meter):
        b = ScenarioBrowser("s5_extract_answer")
        if is_legacy:
            res = goal_step.run_goal(b.run, b.read, {"device": "dev", "tabId": 1, "goal": "open guide #42", "maxSteps": 5}, jev=LegacyJevAdapter(meter), cache=None)
            r_args = prepare_arguments("read", {"tabId": 1, "maxElements": 0}, "compact")
            doc = project_response("read", b.read("read", r_args), "compact", None, r_args)
            return _score(res.get("state") == "arrived", 2, meter, b, len(json.dumps(res)) + len(json.dumps(doc)))
        res = goal_step.run_goal(
            b.run, b.read,
            {"device": "dev", "tabId": 1, "goal": "open guide #42", "extract": "guide_id, license, version", "maxSteps": 5},
            jev=decision_engine, cache=cache,
        )
        ok = res.get("state") == "arrived" and bool(res.get("extracted"))
        return _score(ok, 1, meter, b, len(json.dumps(res)))
    results["s5_extract_answer"] = _run_with_meter(_s5)

    totals = {
        "arrived_count": sum(1 for r in results.values() if r["arrived"]),
        "total_scenarios": len(results),
        "all_arrived": all(r["arrived"] for r in results.values()),
        "total_caller_llm_turns": sum(r["caller_llm_turns"] for r in results.values()),
        "total_decision_api_calls": sum(r["decision_api_calls"] for r in results.values()),
        "total_extract_api_calls": sum(r["extract_api_calls"] for r in results.values()),
        "total_api_tokens": sum(r["api_tokens"] for r in results.values()),
        "total_caller_tokens": sum(r["caller_tokens"] for r in results.values()),
        "total_combined_tokens": sum(r["combined_tokens"] for r in results.values()),
        "total_broker_rtts": sum(r["broker_rtts"] for r in results.values()),
        "total_payload_bytes": sum(r["payload_bytes"] for r in results.values()),
        "total_tool_ms": round(sum(r["tool_ms"] for r in results.values()), 1),
        "total_e2e_ms": round(sum(r["e2e_ms"] for r in results.values()), 1),
    }
    return {
        "mode": mode,
        "constants": {
            "google_decision_ms": GOOGLE_DECISION_MS,
            "jev_decision_ms": JEV_DECISION_MS,
            "interactions_call_ms": INTERACTIONS_CALL_MS,
            "broker_rtt_ms": BROKER_RTT_MS,
            "caller_turn_ms": CALLER_TURN_MS,
        },
        "scenarios": results,
        "totals": totals,
    }


def run_live_smoke():
    """Real non-mocked end-to-end smoke check against configured live Decision/Interactions/Jev APIs."""
    out = {"google_available": decision_engine.google_available(), "jev_available": decision_engine.jev_available(), "checks": []}
    # 1. Public 120-element DOM -> real Google gemini-decision-2
    if out["google_available"]:
        els = [_el(f"n{i}", f"Catalog Item {i}", "a", f"https://example.org/p/{i}") for i in range(119)]
        els.insert(85, _el("e_cart", "View Cart (2)", "a", "https://example.org/cart"))
        page = {"url": "https://example.org/store", "title": "Store", "text": "Catalog page."}
        t0 = time.perf_counter()
        dec = decision_engine.decide_step(goal="go to shopping cart", page=page, elements=els)
        ms = round((time.perf_counter() - t0) * 1000, 1)
        picked_ref = els[dec["pick_index"]]["ref"] if dec.get("pick_index") is not None else None
        out["checks"].append({
            "name": "live_public_120el_google_decisions",
            "ok": picked_ref == "e_cart" and dec.get("pick_probability", 0) >= 0.7 and not dec.get("sensitive"),
            "provider": dec.get("provider"), "picked": picked_ref,
            "probability": round(dec.get("pick_probability", 0), 3), "wall_ms": ms, "usage": dec.get("usage"),
        })
        t0 = time.perf_counter()
        ext = decision_engine.extract_answer("license and version", {"url": "https://docs.example.org/guide/42", "title": "Guide 42", "text": "Release notes. License: MIT. Version: 2.4."})
        ms_e = round((time.perf_counter() - t0) * 1000, 1)
        out["checks"].append({"name": "live_public_interactions_extract", "ok": "MIT" in str(ext) and "2.4" in str(ext), "extracted": ext, "wall_ms": ms_e})
    # 2. Sensitive /login page -> real ZDR TypeSafe jev-1.16.0 (never Google!)
    if out["jev_available"]:
        els = [_el("i1", "Email", "input", role="textbox", el_type="email"), _el("i2", "Password", "input", role="textbox", el_type="password"), _el("b1", "Sign In", "button")]
        page = {"url": "https://accounts.example.org/login", "title": "Sign In", "text": "Enter credentials.", "elements": els}
        t0 = time.perf_counter()
        dec = decision_engine.decide_step(goal="sign in", page=page, elements=els, fields={"Email": "ada@example.org"}, submit=True)
        ms = round((time.perf_counter() - t0) * 1000, 1)
        out["checks"].append({
            "name": "live_sensitive_login_zdr_jev",
            "ok": dec.get("sensitive") is True and "jev" in str(dec.get("provider")) and "Email" in (dec.get("field_picks") or {}) and dec.get("submit_index") == 2,
            "provider": dec.get("provider"), "sensitive": dec.get("sensitive"),
            "field_picks": dec.get("field_picks"), "submit_index": dec.get("submit_index"),
            "wall_ms": ms, "usage": dec.get("usage"),
        })
    out["all_passed"] = bool(out["checks"]) and all(c["ok"] for c in out["checks"])
    return out


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["legacy", "current", "compare", "live"], default="compare")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    if args.mode == "live":
        out = run_live_smoke()
        print(json.dumps(out, indent=2))
        return 0 if out["all_passed"] else 1
    if args.mode == "compare":
        out = {"before": run_suite("legacy"), "after": run_suite("current")}
    else:
        out = run_suite(args.mode)
    if args.json:
        print(json.dumps(out, indent=2))
        return 0
    if args.mode == "compare":
        for label, rep in (("BEFORE (legacy)", out["before"]), ("AFTER (v2, real decision_engine)", out["after"])):
            print(f"\n=== {label} ===")
            print(f"{'Scenario':<22} {'OK':>4} {'Turns':>5} {'Dec':>4} {'Ext':>3} {'CallTok':>7} {'CombTok':>8} {'RTTs':>4} {'ToolMs':>7} {'E2EMs':>8}")
            for name, r in rep["scenarios"].items():
                print(f"{name:<22} {str(r['arrived']):>4} {r['caller_llm_turns']:>5} {r['decision_api_calls']:>4} {r['extract_api_calls']:>3} {r['caller_tokens']:>7} {r['combined_tokens']:>8} {r['broker_rtts']:>4} {r['tool_ms']:>7.1f} {r['e2e_ms']:>8.1f}")
            t = rep["totals"]
            print("-" * 86)
            print(f"TOTALS: ok={t['arrived_count']}/{t['total_scenarios']} turns={t['total_caller_llm_turns']} dec={t['total_decision_api_calls']} ext={t['total_extract_api_calls']} caller_tok={t['total_caller_tokens']} combined_tok={t['total_combined_tokens']} rtts={t['total_broker_rtts']} tool_ms={t['total_tool_ms']} e2e_ms={t['total_e2e_ms']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
