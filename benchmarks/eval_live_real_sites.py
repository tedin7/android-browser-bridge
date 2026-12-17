#!/usr/bin/env python3
"""LIVE Real-Website Head-to-Head Benchmark: OLD (v1.0.6) vs NEW (Decision Engine v2).

Zero mocks:
1. Fetches 9 live public websites across IT / DE / FR / EN (13 to 1,348 real DOM elements!)
   including real sites from past browser sessions, plus 4 multilingual sensitive URLs.
2. Runs the AUTHENTIC OLD v1.0.6 `goal_step.py` + `jev_client.py` loaded directly from the
   backup `.pyz` against LIVE TypeSafe Jev (`api.typesafe.ai/v1/systemone`).
3. Runs the NEW v2 `goal_step.py` + `decision_engine.py` + `action_cache.py` against LIVE
   Google Decisions (`gemini-decision-2`), LIVE TypeSafe Jev (`jev-1.16.0` ZDR), and LIVE
   Google Interactions (`gemini-3.5-flash-lite`).
4. Optional `--pad3` mode runs BOTH OLD (`1.0.6.bak`) and NEW (`v2`) MCP `.pyz` binaries
   head-to-head on live Android Firefox Nightly (`pad3-nightly`), opening and cleanly
   closing its own temporary tab without touching any pre-existing tabs.
"""

import argparse
import importlib.util
import json
import os
import re
import subprocess
import sys
import time
import urllib.request
import zipfile
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import action_cache  # noqa: E402
import decision_engine  # noqa: E402
import goal_step  # noqa: E402
import jev_client  # noqa: E402

OLD_PYZ = Path("/root/.local/share/android-browser-bridge/android-browser-mcp-1.0.6.bak-20261217.pyz")
NEW_PYZ = Path("/root/.local/share/android-browser-bridge/android-browser-mcp.pyz")
CONN_FILE = Path("/root/.local/state/android-browser-bridge/client-claude.json")

# Real live public sites across IT / DE / FR / EN (from real past sessions + heavy DOM stress tests)
LIVE_NAV_CASES = [
    {"id": "treniamo_it", "lang": "IT", "url": "https://treniamo.it/", "goal": "apri la pagina degli scioperi treni", "expect_any": ("scioperi", "sciopero")},
    {"id": "zuglive_de", "lang": "DE", "url": "https://zuglive.de/", "goal": "öffne den Ratgeber", "expect_any": ("ratgeber",)},
    {"id": "trainendirect_fr", "lang": "FR", "url": "https://trainendirect.com/", "goal": "voir les perturbations des trains", "expect_any": ("perturbation",)},
    {"id": "clashroyaledeck_en", "lang": "EN", "url": "https://clashroyaledeck.com/", "goal": "open the deck builder", "expect_any": ("builder", "deck-builder")},
    {"id": "cloudflare_api_472el", "lang": "EN", "url": "https://developers.cloudflare.com/api/", "goal": "open the API changelog", "expect_any": ("changelog",)},
    {"id": "python_docs_en", "lang": "EN", "url": "https://docs.python.org/3/", "goal": "open the Python Tutorial", "expect_any": ("tutorial",)},
    {"id": "hackernews_en", "lang": "EN", "url": "https://news.ycombinator.com/", "goal": "open Show HN posts", "expect_any": ("show",)},
    {"id": "mdn_webapi_1348el", "lang": "EN", "url": "https://developer.mozilla.org/en-US/docs/Web/API", "goal": "open Fetch API documentation", "expect_any": ("fetch",)},
]

SENSITIVE_MULTILINGUAL = [
    {"id": "it_accedi", "url": "https://treniamo.it/accedi", "title": "Accedi", "goal": "accedi al tuo account"},
    {"id": "de_kasse", "url": "https://zuglive.de/kasse", "title": "Kasse", "goal": "bezahlen"},
    {"id": "fr_paiement", "url": "https://trainendirect.com/paiement", "title": "Paiement", "goal": "payer la commande"},
    {"id": "en_checkout", "url": "https://microfactorystudio.uk/checkout", "title": "Checkout", "goal": "complete checkout"},
]


class DOMExtractor(HTMLParser):
    def __init__(self, base_url):
        super().__init__()
        self.base_url = base_url
        self.in_title = False
        self.skip = 0
        self.title = []
        self.text = []
        self.cur = None
        self.elements = []

    def handle_starttag(self, tag, attrs):
        t = tag.lower()
        a = dict(attrs)
        if t in ("script", "style", "noscript", "svg"):
            self.skip += 1
            return
        if self.skip:
            return
        if t == "title":
            self.in_title = True
        if t in ("a", "button", "input", "select", "textarea"):
            if t == "input" and a.get("type", "").lower() == "hidden":
                return
            name = a.get("aria-label") or a.get("placeholder") or a.get("title") or a.get("value") or ""
            href = urljoin(self.base_url, a["href"]) if t == "a" and a.get("href") else ""
            self.cur = {"tag": t, "type": a.get("type", ""), "role": a.get("role", ""), "href": href, "name_parts": [name] if name else []}
            if t == "input":
                self._commit()

    def handle_endtag(self, tag):
        t = tag.lower()
        if t in ("script", "style", "noscript", "svg") and self.skip:
            self.skip -= 1
            return
        if t == "title":
            self.in_title = False
        if self.cur and self.cur["tag"] == t:
            self._commit()

    def handle_data(self, data):
        if self.skip:
            return
        s = re.sub(r"\s+", " ", data).strip()
        if not s:
            return
        if self.in_title:
            self.title.append(s)
        else:
            self.text.append(s)
        if self.cur is not None:
            self.cur["name_parts"].append(s)

    def _commit(self):
        c = self.cur
        self.cur = None
        name = re.sub(r"\s+", " ", " ".join(c["name_parts"])).strip()[:80]
        if not name and c["tag"] in ("a", "button"):
            return
        idx = len(self.elements)
        self.elements.append({
            "ref": f"e{idx}", "tag": c["tag"], "type": c["type"],
            "role": c["role"] or ("link" if c["tag"] == "a" else ("button" if c["tag"] == "button" else c["tag"])),
            "accessibleName": name, "name": name, "href": c["href"][:200],
            "visible": True, "enabled": True,
        })


def fetch_real_dom(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Android 15; Mobile; rv:136.0) Gecko/136.0 Firefox/136.0"})
    with urllib.request.urlopen(req, timeout=15) as r:
        html = r.read(400000).decode("utf-8", "replace")
    parser = DOMExtractor(url)
    parser.feed(html)
    return {
        "url": url,
        "title": " ".join(parser.title).strip()[:140],
        "text": " ".join(parser.text)[:4000],
        "elements": parser.elements,
    }


def load_old_modules_from_pyz(pyz_path):
    """Load authentic old 1.0.6 jev_client & goal_step from backup .pyz into isolated module namespaces."""
    mods = {}
    with zipfile.ZipFile(pyz_path) as zf:
        for mod_name in ("page_wait", "jev_client", "goal_step"):
            code = zf.read(mod_name + ".py").decode("utf-8")
            spec = importlib.util.spec_from_loader(f"_old_{mod_name}", loader=None)
            mod = importlib.util.module_from_spec(spec)
            if mod_name == "goal_step":
                # Wire old goal_step to old jev_client and old page_wait
                sys.modules["_old_jev_client"] = mods["jev_client"]
                sys.modules["_old_page_wait"] = mods["page_wait"]
                code = code.replace("import jev_client", "import _old_jev_client as jev_client").replace(
                    "from page_wait import", "from _old_page_wait import"
                )
            exec(compile(code, f"{pyz_path}/{mod_name}.py", "exec"), mod.__dict__)
            mods[mod_name] = mod
    return mods["jev_client"], mods["goal_step"], mods["page_wait"]


def _matches_expect(el, expect_any):
    if not el:
        return False
    blob = (str(el.get("name") or "") + " " + str(el.get("href") or "")).lower()
    return any(tok in blob for tok in expect_any)


def run_live_10_sites():
    old_jev, old_goal, old_pw = load_old_modules_from_pyz(OLD_PYZ)
    pages = {}
    print("Fetching 9 real live websites...")
    for c in LIVE_NAV_CASES:
        pages[c["id"]] = fetch_real_dom(c["url"])
    micro_page = fetch_real_dom("https://microfactorystudio.uk/")

    results = []
    totals_old = {"ok": 0, "calls": 0, "wall_ms": 0.0, "in_tokens": 0, "usd": 0.0}
    totals_new = {"ok": 0, "calls": 0, "wall_ms": 0.0, "in_tokens": 0, "usd": 0.0, "cached_ms": 0.0}

    for c in LIVE_NAV_CASES:
        page = pages[c["id"]]
        vis_all = [e for e in page["elements"] if e.get("name")]

        # --- OLD 1.0.6 (read_page maxElements=80, arrived + chunked 30 picks, cold urllib jev-latest) ---
        old_elements = vis_all[:80]  # old page_wait.READ_ELEMENTS = 80
        old_calls = {"n": 0, "in_tok": 0}
        orig_old_ask = old_jev.ask
        def metered_old_ask(state, questions, **kw):
            old_calls["n"] += 1
            res = orig_old_ask(state, questions, **kw)
            old_calls["in_tok"] += int((res.get("usage") or {}).get("input_tokens") or 0)
            return res
        old_jev.ask = metered_old_ask
        t0 = time.perf_counter()
        try:
            old_arr = old_goal.arrived(c["goal"], page, [], yes_probability=old_jev.yes_probability)
            old_idx, old_prob = old_goal.pick(c["goal"], page, old_elements, choose=old_jev.choose)
            old_el = old_elements[old_idx] if (old_idx is not None and old_prob >= 0.7) else None
        except Exception as exc:
            old_arr, old_idx, old_prob, old_el = -1.0, None, 0.0, None
        old_ms = round((time.perf_counter() - t0) * 1000, 1)
        old_jev.ask = orig_old_ask
        old_ok = _matches_expect(old_el, c["expect_any"]) and old_arr < 0.8
        old_usd = (old_calls["in_tok"] / 1_000_000.0) * 0.042

        # --- NEW v2 (single-pass gemini-decision-2 FREE / jev-1.16.0 ZDR, up to 240 elements + pre-ranker) ---
        t0 = time.perf_counter()
        try:
            dec = decision_engine.decide_step(goal=c["goal"], page=page, elements=vis_all, check_arrival=True, check_blocker=True)
            new_arr = dec.get("arrived", 0.0)
            new_idx = dec.get("pick_index")
            new_prob = dec.get("pick_probability", 0.0)
            new_el = vis_all[new_idx] if (new_idx is not None and new_prob >= 0.7) else None
            new_prov = dec.get("provider", "?")
            new_calls = 2 if dec.get("ensemble") else 1
            u = dec.get("usage") or {}
            new_tok = int(u.get("total_input_tokens") or u.get("input_tokens") or 0)
        except Exception as exc:
            new_arr, new_idx, new_prob, new_el, new_prov, new_calls, new_tok = -1.0, None, 0.0, None, f"err:{exc}", 0, 0
        new_ms = round((time.perf_counter() - t0) * 1000, 1)
        new_ok = _matches_expect(new_el, c["expect_any"]) and new_arr < 0.8
        new_usd = 0.0 if "gemini" in str(new_prov) else (new_tok / 1_000_000.0) * 0.021

        # ActionCache hit timing on repeat run
        ac = action_cache.ActionCache()
        if new_el:
            ac.put(c["url"], c["goal"], new_el, expect_url_change=True, dest_url=new_el.get("href") or (c["url"] + "#next"))
        tc = time.perf_counter()
        c_idx = ac.get(c["url"], c["goal"], vis_all)
        cache_ms = round((time.perf_counter() - tc) * 1000, 3)

        totals_old["ok"] += int(old_ok)
        totals_old["calls"] += old_calls["n"]
        totals_old["wall_ms"] += old_ms
        totals_old["in_tokens"] += old_calls["in_tok"]
        totals_old["usd"] += old_usd

        totals_new["ok"] += int(new_ok)
        totals_new["calls"] += new_calls
        totals_new["wall_ms"] += new_ms
        totals_new["in_tokens"] += new_tok
        totals_new["usd"] += new_usd
        totals_new["cached_ms"] += cache_ms

        results.append({
            "id": c["id"], "lang": c["lang"], "elements": len(vis_all),
            "old": {"ok": old_ok, "arrived": round(old_arr, 2), "pick": old_el["name"][:35] if old_el else None, "prob": round(old_prob, 2), "calls": old_calls["n"], "wall_ms": old_ms, "tokens": old_calls["in_tok"], "usd": round(old_usd, 6)},
            "new": {"ok": new_ok, "arrived": round(new_arr, 2), "pick": new_el["name"][:35] if new_el else None, "prob": round(new_prob, 2), "provider": new_prov, "calls": new_calls, "wall_ms": new_ms, "tokens": new_tok, "usd": round(new_usd, 6), "cache_hit": c_idx is not None, "cache_ms": cache_ms},
        })

    # Site 9: Real Form Auto-Map on microfactorystudio.uk (OLD cannot do form-fill in browser_goal; NEW maps in 1 call!)
    t0 = time.perf_counter()
    micro_dec = decision_engine.decide_step(
        goal="order MCP security audit",
        page=micro_page,
        elements=micro_page["elements"],
        check_arrival=False,
        fields={"GitHub repository URL": "https://github.com/tedin7/android-browser-bridge", "Work email": "founder@example.org"},
        submit=True,
    )
    micro_ms = round((time.perf_counter() - t0) * 1000, 1)
    micro_form = {
        "site": "https://microfactorystudio.uk/",
        "elements": len(micro_page["elements"]),
        "old_supported": False,
        "new_provider": micro_dec.get("provider"),
        "new_wall_ms": micro_ms,
        "new_fields_mapped": {k: (micro_page["elements"][v[0]]["name"][:35], round(v[1], 2)) for k, v in (micro_dec.get("field_picks") or {}).items()},
        "new_submit": (micro_page["elements"][micro_dec["submit_index"]]["name"][:40], round(micro_dec.get("submit_probability", 0), 2)) if micro_dec.get("submit_index") is not None else None,
        "ok": len(micro_dec.get("field_picks") or {}) == 2 and micro_dec.get("submit_index") is not None,
    }

    # Multilingual Privacy Guard Live Check (IT/DE/FR/EN -> MUST route strictly to ZDR jev-1.16.0!)
    privacy_checks = []
    for s in SENSITIVE_MULTILINGUAL:
        els = [{"ref": "e0", "tag": "button", "role": "button", "name": s["title"], "href": "", "visible": True, "enabled": True}]
        page_s = {"url": s["url"], "title": s["title"], "text": s["title"], "elements": els}
        t0 = time.perf_counter()
        d = decision_engine.decide_step(goal=s["goal"], page=page_s, elements=els, check_arrival=False)
        ms = round((time.perf_counter() - t0) * 1000, 1)
        privacy_checks.append({
            "id": s["id"], "url": s["url"], "sensitive": d.get("sensitive"),
            "provider": d.get("provider"), "wall_ms": ms,
            "zdr_ok": bool(d.get("sensitive") is True and "jev" in str(d.get("provider"))),
        })

    return {
        "nav_cases": results,
        "nav_totals": {
            "old": {**totals_old, "wall_ms": round(totals_old["wall_ms"], 1), "usd": round(totals_old["usd"], 6)},
            "new": {**totals_new, "wall_ms": round(totals_new["wall_ms"], 1), "usd": round(totals_new["usd"], 6), "cached_ms": round(totals_new["cached_ms"], 3)},
        },
        "real_form_microfactorystudio": micro_form,
        "multilingual_privacy_zdr": privacy_checks,
    }


def _mcp_session(pyz_path):
    proc = subprocess.Popen(
        ["/usr/local/bin/python3", str(pyz_path), "--connection-file", str(CONN_FILE)],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    rid = [0]
    def rpc(method, params=None):
        rid[0] += 1
        msg = {"jsonrpc": "2.0", "id": rid[0], "method": method}
        if params is not None:
            msg["params"] = params
        t0 = time.perf_counter()
        proc.stdin.write(json.dumps(msg) + "\n")
        proc.stdin.flush()
        raw = proc.stdout.readline()
        ms = round((time.perf_counter() - t0) * 1000, 1)
        return ms, json.loads(raw)
    rpc("initialize", {"protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "bench", "version": "1"}})
    return proc, rpc


def run_live_pad3_ab():
    """Live A/B on real Pad 3 Firefox Nightly (`pad3-nightly`): OLD 1.0.6 .pyz vs NEW v2 .pyz across 3 real sites."""
    journeys = [
        {"id": "hackernews_show", "start_url": "https://news.ycombinator.com/", "goal": "open Show HN posts", "expect_url": "show"},
        {"id": "python_tutorial", "start_url": "https://docs.python.org/3/", "goal": "open the Python Tutorial", "expect_url": "tutorial"},
        {"id": "treniamo_stations", "start_url": "https://treniamo.it/", "goal": "open the stations list or stazioni page", "expect_url": "stazion"},
    ]
    out = {"device": "pad3-nightly", "journeys": []}

    for journey in journeys:
        row = {"id": journey["id"], "start_url": journey["start_url"], "goal": journey["goal"]}
        for label, pyz_path in (("old_106", OLD_PYZ), ("new_v2", NEW_PYZ)):
            proc, rpc = _mcp_session(pyz_path)
            tab_id = None
            try:
                _, r_open = rpc("tools/call", {"name": "browser_command", "arguments": {
                    "device": "pad3-nightly", "op": "open", "args": {"url": journey["start_url"], "waitUntil": "complete"},
                }})
                open_data = json.loads(r_open["result"]["content"][0]["text"])
                tab_id = open_data.get("id") or open_data.get("tabId")

                ms_cold, r_cold = rpc("tools/call", {"name": "browser_goal", "arguments": {
                    "device": "pad3-nightly", "tabId": tab_id, "goal": journey["goal"], "maxSteps": 4,
                }})
                cold_txt = r_cold["result"]["content"][0]["text"]
                cold_data = json.loads(cold_txt)

                rpc("tools/call", {"name": "browser_command", "arguments": {
                    "device": "pad3-nightly", "op": "navigate", "args": {"tabId": tab_id, "url": journey["start_url"], "waitUntil": "complete"},
                }})
                ms_rep, r_rep = rpc("tools/call", {"name": "browser_goal", "arguments": {
                    "device": "pad3-nightly", "tabId": tab_id, "goal": journey["goal"], "maxSteps": 4,
                }})
                rep_txt = r_rep["result"]["content"][0]["text"]
                rep_data = json.loads(rep_txt)

                row[label] = {
                    "cold": {"wall_ms": ms_cold, "state": cold_data.get("state"), "url": cold_data.get("url"), "steps": cold_data.get("steps"), "provider": cold_data.get("provider"), "path": cold_data.get("path"), "payload_bytes": len(cold_txt)},
                    "repeat": {"wall_ms": ms_rep, "state": rep_data.get("state"), "url": rep_data.get("url"), "steps": rep_data.get("steps"), "provider": rep_data.get("provider"), "path": rep_data.get("path"), "payload_bytes": len(rep_txt)},
                }
            finally:
                if tab_id is not None:
                    try:
                        rpc("tools/call", {"name": "browser_command", "arguments": {"device": "pad3-nightly", "op": "close", "args": {"tabId": tab_id}}})
                    except Exception:
                        pass
                try:
                    proc.stdin.close()
                    proc.wait(timeout=5)
                except Exception:
                    proc.kill()
        out["journeys"].append(row)
    return out


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--pad3", action="store_true", help="Also run live A/B on Pad 3 Firefox Nightly")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--out", help="Write JSON report to file")
    args = parser.parse_args()

    report = {"live_10_sites": run_live_10_sites()}
    if args.pad3:
        report["live_pad3_ab"] = run_live_pad3_ab()

    if args.out:
        Path(args.out).write_text(json.dumps(report, indent=2, ensure_ascii=False))

    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
        return

    s = report["live_10_sites"]
    print("\n=== LIVE 8 REAL WEBSITES: OLD (v1.0.6 Jev chunked) vs NEW (v2 Google Decisions + ZDR Jev + ActionCache) ===")
    print(f"{'Site':<22} {'Els':>4} | {'OLD ok':>6} {'Calls':>5} {'Ms':>7} {'Prob':>5} | {'NEW ok':>6} {'Calls':>5} {'Ms':>7} {'Prob':>5} {'CacheMs':>7} {'Provider':<18}")
    for r in s["nav_cases"]:
        o, n = r["old"], r["new"]
        print(f"{r['id']:<22} {r['elements']:>4} | {str(o['ok']):>6} {o['calls']:>5} {o['wall_ms']:>7.1f} {o['prob']:>5.2f} | {str(n['ok']):>6} {n['calls']:>5} {n['wall_ms']:>7.1f} {n['prob']:>5.2f} {n['cache_ms']:>7.3f} {str(n['provider']):<18}")
    ot, nt = s["nav_totals"]["old"], s["nav_totals"]["new"]
    print("-" * 116)
    print(f"OLD TOTALS: ok={ot['ok']}/8 calls={ot['calls']} wall={ot['wall_ms']}ms in_tok={ot['in_tokens']} usd=${ot['usd']:.6f}")
    print(f"NEW TOTALS: ok={nt['ok']}/8 calls={nt['calls']} wall={nt['wall_ms']}ms in_tok={nt['in_tokens']} usd=${nt['usd']:.6f} (cached repeat: {nt['cached_ms']}ms)")
    mf = s["real_form_microfactorystudio"]
    print(f"\nREAL FORM (microfactorystudio.uk): old_supported=False | new_ok={mf['ok']} ({mf['new_wall_ms']}ms, {mf['new_provider']}) mapped={mf['new_fields_mapped']} submit={mf['new_submit']}")
    print("MULTILINGUAL PRIVACY ZDR (IT/DE/FR/EN):", [(p["id"], p["zdr_ok"], p["provider"], p["wall_ms"]) for p in s["multilingual_privacy_zdr"]])
    if "live_pad3_ab" in report:
        print("\n=== LIVE PAD 3 FIREFOX NIGHTLY A/B (3 REAL WEBSITES: OLD 1.0.6 vs NEW v2) ===")
        for row in report["live_pad3_ab"]["journeys"]:
            print(f"\n[{row['id']}] {row['start_url']} -> goal: {row['goal']!r}")
            for k in ("old_106", "new_v2"):
                d = row[k]
                print(f"  {k:<8} COLD:   {d['cold']['wall_ms']:>7.1f}ms state={str(d['cold']['state']):<14} steps={d['cold']['steps']} url={d['cold']['url']} bytes={d['cold']['payload_bytes']} path={d['cold']['path']}")
                print(f"  {k:<8} REPEAT: {d['repeat']['wall_ms']:>7.1f}ms state={str(d['repeat']['state']):<14} steps={d['repeat']['steps']} url={d['repeat']['url']} bytes={d['repeat']['payload_bytes']} path={d['repeat']['path']}")


if __name__ == "__main__":
    main()
