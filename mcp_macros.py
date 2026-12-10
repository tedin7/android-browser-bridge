"""Compound 1-turn browser macros built from fixed operations only."""
import hashlib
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


def _observe_tab(url, token, device, tab_id, execute_command, observations, *,
                 text_limit=None, max_elements=None, since_snapshot=None):
    raw_read_args = {"tabId": tab_id}
    if text_limit is not None:
        raw_read_args["textLimit"] = text_limit
    if max_elements is not None:
        raw_read_args["maxElements"] = max_elements
    read_args = prepare_arguments("read", raw_read_args, "compact")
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
        text_limit=args.get("textLimit"), max_elements=args.get("maxElements"),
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
        text_limit=args.get("textLimit"), max_elements=args.get("maxElements"),
    )
    return {**projected, "tabId": tab_id, "snapshotId": obs.get("snapshotId")}


def _macro_click_and_confirm_modal(url, token, device, args, execute_command, _observations):
    tab_id = _require_tab_id(args)
    trigger = _extract_target(args, "trigger")
    confirm = _extract_target(args, "confirm")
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


def _macro_fill_form(url, token, device, args, execute_command, observations):
    tab_id = _require_tab_id(args)
    fields = args.get("fields")
    if not isinstance(fields, list):
        raise ValueError("INVALID_ARGUMENT: fill_form requires fields list")
    results = []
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
        step_args = {"tabId": tab_id, "autoScroll": True, **{k: v for k, v in field.items() if k != "op"}}
        res = execute_command(url, token, device, op, step_args)
        results.append({"op": op, "result": res})
    if args.get("submit") is not None:
        if not isinstance(args["submit"], dict):
            raise ValueError("INVALID_ARGUMENT: submit must be an object")
        sub_res = _click_target(url, token, device, tab_id, _extract_target(args["submit"]), execute_command)
        results.append({"op": "click", "result": sub_res})
    out = {"ok": True, "results": results}
    if args.get("observeAfter") or args.get("snapshotId") is not None:
        _, obs = _observe_tab(
            url, token, device, tab_id, execute_command, observations,
            since_snapshot=args.get("snapshotId"),
        )
        out["observation"] = obs
    return out


def _macro_act_and_observe(url, token, device, args, execute_command, observations):
    tab_id = _require_tab_id(args)
    actions = args.get("actions")
    if not isinstance(actions, list):
        raise ValueError("INVALID_ARGUMENT: act_and_observe requires actions list")
    results = []
    for action in actions:
        if not isinstance(action, dict) or not isinstance(action.get("op"), str):
            raise ValueError("INVALID_ARGUMENT: each action requires an op string")
        act_args = {"tabId": tab_id, "autoScroll": True, **(action.get("args") or {})}
        res = execute_command(url, token, device, action["op"], act_args)
        results.append({"op": action["op"], "result": res})
    _, obs = _observe_tab(
        url, token, device, tab_id, execute_command, observations,
        since_snapshot=args.get("snapshotId"),
    )
    return {"ok": True, "results": results, "observation": obs}


def _macro_read_tabs(url, token, device, args, execute_command, _observations):
    tab_ids = args.get("tabIds")
    if tab_ids is None:
        tabs_res = execute_command(url, token, device, "tabs", {})
        tab_list = tabs_res if isinstance(tabs_res, list) else (tabs_res.get("tabs", []) if isinstance(tabs_res, dict) else [])
        tab_ids = [t["id"] for t in tab_list if isinstance(t, dict) and isinstance(t.get("id"), int)]
    elif not isinstance(tab_ids, list) or any(isinstance(t, bool) or not isinstance(t, int) for t in tab_ids):
        raise ValueError("INVALID_ARGUMENT: tabIds must be a list of integer tab IDs")

    def _read_one(tid):
        raw_read_args = {"tabId": tid}
        if args.get("textLimit") is not None:
            raw_read_args["textLimit"] = args["textLimit"]
        if args.get("maxElements") is not None:
            raw_read_args["maxElements"] = args["maxElements"]
        read_args = prepare_arguments("read", raw_read_args, "compact")
        raw = execute_command(url, token, device, "read", read_args)
        projected = project_response("read", raw, "compact", None, read_args)
        return {"tabId": tid, **(projected if isinstance(projected, dict) else {"result": projected})}

    if not tab_ids:
        return {"tabs": []}
    if len(tab_ids) == 1:
        return {"tabs": [_read_one(tab_ids[0])]}
    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(max_workers=4) as pool:
        summaries = list(pool.map(_read_one, tab_ids))
    return {"tabs": summaries}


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
