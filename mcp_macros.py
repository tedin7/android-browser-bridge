"""Compound 1-turn browser macros built from fixed operations only.

Optimizations:
- Batch-fused `fill_form` and `act_and_observe`: executes all steps (+ optional submit & read)
  in ONE single broker `batch` RTT, automatically falling back to per-step recovery ONLY if
  a step fails on ARIA/offscreen controls (cuts broker RTTs 3x–6x on real hardware).
- Semantic `fill_form` dict mode: pass `fields: {"Full Name": "Ada", "Accept": true}` to
  auto-map all form controls in ONE Decision API call + ONE batch write (zero prior `read` turn).
"""
import hashlib
import time
from response_policy import prepare_arguments, project_response

MACRO_NAMES = (
    "open_and_read",
    "navigate_and_read",
    "click_and_confirm_modal",
    "click_and_wait",
    "choose_option",
    "fill_form",
    "act_and_observe",
    "read_tabs",
)

_TARGET_KEYS = ("selector", "ref", "name", "role", "label", "testId", "textQuery", "exact")


def _require_tab_id(args):
    tab_id = args.get("tabId")
    if isinstance(tab_id, bool) or not isinstance(tab_id, int) or tab_id < 0:
        raise ValueError("INVALID_ARGUMENT: macro requires an integer tabId")
    return tab_id


def _extract_target(args, prefix=None):
    if prefix:
        mapping = {
            f"{prefix}Selector": "selector",
            f"{prefix}Ref": "ref",
            f"{prefix}Name": "name",
            f"{prefix}Role": "role",
            f"{prefix}Label": "label",
            f"{prefix}TestId": "testId",
            f"{prefix}TextQuery": "textQuery",
        }
        target = {dest: args[src] for src, dest in mapping.items() if args.get(src) is not None}
    else:
        target = {k: args[k] for k in _TARGET_KEYS if args.get(k) is not None}
    if not target:
        label = prefix or "target"
        raise ValueError(f"INVALID_ARGUMENT: missing {label} selector, ref, or name")
    return target


def _looks_like_spa_skeleton(raw):
    if not isinstance(raw, dict) or "readyState" not in raw:
        return False
    if raw.get("readyState") != "complete":
        return True
    els = raw.get("elements")
    if isinstance(els, list) and len(els) <= 6:
        text = str(raw.get("text") or "").strip()
        if len(text) < 120 or "loading" in text[:80].lower():
            return True
    return False


def _observe_tab(url, token, device, tab_id, execute_command, observations, *,
                 text_limit=None, max_elements=None, since_snapshot=None, pre_raw=None, wait_spa=False):
    raw_read_args = {"tabId": tab_id}
    if text_limit is not None:
        raw_read_args["textLimit"] = text_limit
    if max_elements is not None:
        raw_read_args["maxElements"] = max_elements
    read_args = prepare_arguments("read", raw_read_args, "compact")
    if pre_raw is not None:
        raw = pre_raw
    else:
        raw = execute_command(url, token, device, "read", read_args)
        if wait_spa and _looks_like_spa_skeleton(raw):
            deadline = time.monotonic() + 2.5
            while time.monotonic() < deadline and _looks_like_spa_skeleton(raw):
                time.sleep(0.25)
                raw = execute_command(url, token, device, "read", read_args)
    projected = project_response("read", raw, "compact", None, read_args)
    client_id = hashlib.sha256(token.encode()).hexdigest()
    obs = observations.observe(
        client_id=client_id,
        device=device,
        tab_id=tab_id,
        region_args=read_args,
        observation=projected,
        since_snapshot=since_snapshot,
    )
    return projected, obs


def _click_target(url, token, device, tab_id, target, execute_command):
    if "selector" not in target and "ref" not in target and "name" in target:
        located = execute_command(url, token, device, "locate", {"tabId": tab_id, "name": target["name"], "maxElements": 5})
        elements = located.get("elements", []) if isinstance(located, dict) else []
        if elements:
            first = elements[0]
            resolved = {"ref": first["ref"]} if "ref" in first else ({"selector": first["selector"]} if "selector" in first else target)
            return execute_command(url, token, device, "click", {"tabId": tab_id, **resolved, "waitForSettle": True, "autoScroll": True})
    return execute_command(url, token, device, "click", {"tabId": tab_id, **target, "waitForSettle": True, "autoScroll": True})


def _is_direct_target(target):
    return "ref" in target or "selector" in target


_PRE_DISPATCH_BATCH_ERRORS = ("UNSUPPORTED_OPERATION",)
_IDEMPOTENT_FIELD_OPS = frozenset({"fill", "check", "select", "clear"})
_NON_NAV_BATCH_OPS = frozenset({"fill", "type", "clear", "check", "select", "scroll", "hover", "focus", "wait"})
_RECOVERABLE_FIELD_ERRORS = ("INVALID_TARGET", "NOT_VISIBLE")


def _run_fused_batch(url, token, device, tab_id, planned_steps, execute_command):
    """Execute planned_steps in 1 single broker `batch` RTT; never blindly replay non-idempotent writes."""
    if len(planned_steps) <= 1:
        results = []
        for op, step_args in planned_steps:
            res = execute_command(url, token, device, op, {"tabId": tab_id, "autoScroll": True, **step_args})
            results.append({"op": op, "result": res})
        return results

    batch_payload = {
        "tabId": tab_id,
        "steps": [
            {"op": op, "args": {k: v for k, v in step_args.items() if k != "autoScroll"}}
            for op, step_args in planned_steps
        ],
    }
    try:
        batch_res = execute_command(url, token, device, "batch", batch_payload)
    except RuntimeError as exc:
        msg = str(exc)
        can_replay_pre = any(code in msg for code in _PRE_DISPATCH_BATCH_ERRORS)
        can_recover_fields = (
            any(code in msg for code in _RECOVERABLE_FIELD_ERRORS)
            and all(op in _IDEMPOTENT_FIELD_OPS or op == "read" for op, _ in planned_steps)
        )
        if can_replay_pre or can_recover_fields:
            results = []
            for op, step_args in planned_steps:
                res = execute_command(url, token, device, op, {"tabId": tab_id, "autoScroll": True, **step_args})
                results.append({"op": op, "result": res})
            return results
        raise

    if isinstance(batch_res, dict) and not batch_res.get("error") and isinstance(batch_res.get("results"), list):
        raw_results = batch_res["results"]
        if len(raw_results) == len(planned_steps) and not any(isinstance(r, dict) and r.get("error") for r in raw_results):
            return raw_results

    # Partial batch failure (e.g. ARIA checkbox/listbox or offscreen element):
    # Use the broker's explicit error.index so we NEVER replay already-completed steps AND never skip the failed step.
    err_obj = batch_res.get("error") if isinstance(batch_res, dict) else None
    raw_results = list(batch_res.get("results") or []) if isinstance(batch_res, dict) else []
    err_idx = err_obj.get("index") if isinstance(err_obj, dict) else None
    if isinstance(err_idx, int) and not isinstance(err_idx, bool) and 0 <= err_idx < len(planned_steps):
        completed = [r for r in raw_results[:err_idx] if not (isinstance(r, dict) and r.get("error"))]
        start_idx = err_idx
    else:
        raise RuntimeError(str((err_obj or {}).get("message") or "ACTION_ERROR: batch step failed"))

    for op, step_args in planned_steps[start_idx:]:
        res = execute_command(url, token, device, op, {"tabId": tab_id, "autoScroll": True, **step_args})
        completed.append({"op": op, "result": res})
    return completed


def _macro_open_and_read(url, token, device, args, execute_command, observations):
    target_url = args.get("url")
    if not isinstance(target_url, str) or not target_url:
        raise ValueError("INVALID_ARGUMENT: open_and_read requires url")
    open_args = {"url": target_url, "waitUntil": args.get("waitUntil", "complete"), "waitForSettle": True}
    opened = execute_command(url, token, device, "open", open_args)
    tab_id = opened.get("tabId") if isinstance(opened, dict) else None
    if tab_id is None and isinstance(opened, dict):
        tab_id = opened.get("id")
    if isinstance(tab_id, bool) or not isinstance(tab_id, int):
        raise RuntimeError("open did not return a valid tabId")
    projected, obs = _observe_tab(
        url, token, device, tab_id, execute_command, observations,
        text_limit=args.get("textLimit"), max_elements=args.get("maxElements"), wait_spa=True,
    )
    return {**projected, "tabId": tab_id, "snapshotId": obs.get("snapshotId")}


def _macro_navigate_and_read(url, token, device, args, execute_command, observations):
    tab_id = _require_tab_id(args)
    target_url = args.get("url")
    if not isinstance(target_url, str) or not target_url:
        raise ValueError("INVALID_ARGUMENT: navigate_and_read requires url")
    execute_command(url, token, device, "navigate", {
        "tabId": tab_id, "url": target_url, "waitUntil": "complete", "waitForSettle": True,
    })
    projected, obs = _observe_tab(
        url, token, device, tab_id, execute_command, observations,
        text_limit=args.get("textLimit"), max_elements=args.get("maxElements"), wait_spa=True,
    )
    return {**projected, "tabId": tab_id, "snapshotId": obs.get("snapshotId")}


def _macro_click_and_confirm_modal(url, token, device, args, execute_command, _observations):
    tab_id = _require_tab_id(args)
    trigger = _extract_target(args, "trigger")
    confirm = _extract_target(args, "confirm")
    if _is_direct_target(trigger) and _is_direct_target(confirm):
        planned = [
            ("click", {**trigger, "waitForSettle": True}),
            ("click", {**confirm, "waitForSettle": True}),
        ]
        results = _run_fused_batch(url, token, device, tab_id, planned, execute_command)
        return {"ok": True, "triggered": results[0]["result"], "confirmed": results[1]["result"]}
    triggered = _click_target(url, token, device, tab_id, trigger, execute_command)
    confirmed = _click_target(url, token, device, tab_id, confirm, execute_command)
    return {"ok": True, "triggered": triggered, "confirmed": confirmed}


def _macro_click_and_wait(url, token, device, args, execute_command, observations):
    tab_id = _require_tab_id(args)
    target = _extract_target(args)
    _click_target(url, token, device, tab_id, target, execute_command)
    wait_args = {"tabId": tab_id}
    if args.get("waitForSelector") is not None:
        wait_args["selector"] = args["waitForSelector"]
    if args.get("waitForText") is not None:
        wait_args["textQuery"] = args["waitForText"]
    if len(wait_args) > 1:
        execute_command(url, token, device, "wait", wait_args)
    _, obs = _observe_tab(
        url, token, device, tab_id, execute_command, observations,
        since_snapshot=args.get("snapshotId"),
    )
    return obs


def _macro_choose_option(url, token, device, args, execute_command, _observations):
    tab_id = _require_tab_id(args)
    target = _extract_target(args)
    if "value" not in args and "values" not in args:
        raise ValueError("INVALID_ARGUMENT: choose_option requires value")
    select_args = {"tabId": tab_id, **target, "autoScroll": True}
    if "values" in args:
        select_args["values"] = args["values"]
    else:
        select_args["value"] = args["value"]
    return execute_command(url, token, device, "select", select_args)


def _macro_fill_form_semantic(url, token, device, tab_id, args, execute_command, observations):
    """Semantic dict form fill: maps {label: value} via 1 Decision API call + 1 batch RTT (strictly capped to 1 step)."""
    import goal_step

    goal = str(args.get("goal") or "fill form")
    submit = bool(args.get("submit"))
    def run(op, values):
        return execute_command(url, token, device, op, values)
    res = goal_step.run_goal(
        run, run,
        {
            "device": device,
            "tabId": tab_id,
            "goal": goal,
            "fields": args["fields"],
            "submit": submit,
            "maxSteps": 1,
            "stopAfterFill": True,
            "skipArrivalCheck": True,
            **({"private": args["private"]} if "private" in args else {}),
        },
    )
    if args.get("observeAfter") or args.get("snapshotId") is not None:
        _, obs = _observe_tab(
            url, token, device, tab_id, execute_command, observations,
            since_snapshot=args.get("snapshotId"),
        )
        res["observation"] = obs
    return res


def _macro_fill_form(url, token, device, args, execute_command, observations):
    tab_id = _require_tab_id(args)
    fields = args.get("fields")
    if isinstance(fields, dict):
        return _macro_fill_form_semantic(url, token, device, tab_id, args, execute_command, observations)
    if not isinstance(fields, list):
        raise ValueError("INVALID_ARGUMENT: fill_form requires fields list or object")

    planned = []
    for field in fields:
        if not isinstance(field, dict):
            raise ValueError("INVALID_ARGUMENT: each field must be an object")
        op = field.get("op")
        if not op:
            if "checked" in field:
                op = "check"
            elif "values" in field:
                op = "select"
            else:
                op = "fill"
        step_args = {k: v for k, v in field.items() if k != "op"}
        planned.append((op, step_args))

    submit_spec = args.get("submit")
    if submit_spec is not None and not isinstance(submit_spec, dict):
        raise ValueError("INVALID_ARGUMENT: submit must be an object")

    want_observe = bool(args.get("observeAfter") or args.get("snapshotId") is not None)
    read_args = None
    # Never fuse a trailing `read` after a navigating `submit` click (same-URL batch invariant).
    if want_observe and submit_spec is None and len(planned) < 25:
        read_args = prepare_arguments("read", {"tabId": tab_id}, "compact")
        planned.append(("read", {k: v for k, v in read_args.items() if k != "tabId"}))

    results = _run_fused_batch(url, token, device, tab_id, planned, execute_command)

    pre_raw = None
    if read_args is not None and results and results[-1].get("op") == "read":
        pre_raw = results.pop()["result"]

    if submit_spec is not None:
        sub_res = _click_target(url, token, device, tab_id, _extract_target(submit_spec), execute_command)
        results.append({"op": "click", "result": sub_res})

    out = {"ok": True, "results": results}
    if want_observe:
        _, obs = _observe_tab(
            url, token, device, tab_id, execute_command, observations,
            since_snapshot=args.get("snapshotId"),
            pre_raw=pre_raw,
        )
        out["observation"] = obs
    return out


def _macro_act_and_observe(url, token, device, args, execute_command, observations):
    tab_id = _require_tab_id(args)
    actions = args.get("actions")
    if not isinstance(actions, list):
        raise ValueError("INVALID_ARGUMENT: act_and_observe requires actions list")
    planned = []
    for action in actions:
        if not isinstance(action, dict) or not isinstance(action.get("op"), str):
            raise ValueError("INVALID_ARGUMENT: each action requires an op string")
        planned.append((action["op"], dict(action.get("args") or {})))

    read_args = prepare_arguments("read", {"tabId": tab_id}, "compact")
    # Never fuse a trailing `read` inside batch when any action may navigate (same-URL batch invariant).
    can_fuse_read = (
        len(planned) < 25
        and all(op in _NON_NAV_BATCH_OPS for op, _ in planned)
    )
    if can_fuse_read:
        planned.append(("read", {k: v for k, v in read_args.items() if k != "tabId"}))

    results = _run_fused_batch(url, token, device, tab_id, planned, execute_command)
    pre_raw = None
    if can_fuse_read and results and results[-1].get("op") == "read":
        pre_raw = results.pop()["result"]

    _, obs = _observe_tab(
        url, token, device, tab_id, execute_command, observations,
        since_snapshot=args.get("snapshotId"),
        pre_raw=pre_raw,
    )
    return {"ok": True, "results": results, "observation": obs}


def _macro_read_tabs(url, token, device, args, execute_command, _observations):
    tab_ids = args.get("tabIds")
    skipped_tabs = []
    if tab_ids is None:
        tabs_res = execute_command(url, token, device, "tabs", {})
        tab_list = tabs_res if isinstance(tabs_res, list) else (tabs_res.get("tabs", []) if isinstance(tabs_res, dict) else [])
        tab_ids = []
        for t in tab_list:
            if not isinstance(t, dict) or not isinstance(t.get("id"), int) or isinstance(t.get("id"), bool):
                continue
            t_url = str(t.get("url") or "")
            if t_url and not t_url.lower().startswith(("http://", "https://")):
                skipped_tabs.append({"tabId": t["id"], "url": t_url, "reason": "non_http_url"})
                continue
            tab_ids.append(t["id"])
    elif not isinstance(tab_ids, list) or any(isinstance(t, bool) or not isinstance(t, int) for t in tab_ids):
        raise ValueError("INVALID_ARGUMENT: tabIds must be a list of integer tab IDs")

    def _read_one(tid):
        raw_read_args = {"tabId": tid}
        if args.get("textLimit") is not None:
            raw_read_args["textLimit"] = args["textLimit"]
        if args.get("maxElements") is not None:
            raw_read_args["maxElements"] = args["maxElements"]
        read_args = prepare_arguments("read", raw_read_args, "compact")
        try:
            raw = execute_command(url, token, device, "read", read_args)
        except Exception as exc:
            return {"tabId": tid, "error": str(exc)}
        projected = project_response("read", raw, "compact", None, read_args)
        return {"tabId": tid, **(projected if isinstance(projected, dict) else {"result": projected})}

    if not tab_ids:
        return {"tabs": [], **({"skippedTabs": skipped_tabs} if skipped_tabs else {})}
    if len(tab_ids) == 1:
        summaries = [_read_one(tab_ids[0])]
    else:
        from concurrent.futures import ThreadPoolExecutor

        with ThreadPoolExecutor(max_workers=4) as pool:
            summaries = list(pool.map(_read_one, tab_ids))
    return {"tabs": summaries, **({"skippedTabs": skipped_tabs} if skipped_tabs else {})}


_MACRO_HANDLERS = {
    "open_and_read": _macro_open_and_read,
    "navigate_and_read": _macro_navigate_and_read,
    "click_and_confirm_modal": _macro_click_and_confirm_modal,
    "click_and_wait": _macro_click_and_wait,
    "choose_option": _macro_choose_option,
    "fill_form": _macro_fill_form,
    "act_and_observe": _macro_act_and_observe,
    "read_tabs": _macro_read_tabs,
}


def execute_macro(url, token, device, macro, args, *, execute_command, observations):
    """Execute one named fixed-operation macro."""
    if not isinstance(device, str) or not device:
        raise ValueError("INVALID_ARGUMENT: device is required")
    if macro not in _MACRO_HANDLERS:
        raise ValueError(f"INVALID_ARGUMENT: Unknown macro {macro!r}")
    if not isinstance(args, dict):
        raise ValueError("INVALID_ARGUMENT: args must be an object")
    return _MACRO_HANDLERS[macro](url, token, device, args, execute_command, observations)
