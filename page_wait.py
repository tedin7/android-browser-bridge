"""Wait for a page to stop changing, and recover clicks on hidden menu entries.

Everything here uses fixed read/click/navigate operations through an injected
dispatcher. Waiting is best effort: a read failure ends the wait without
failing the caller's action, and an action is never repeated except the one
documented recovery click (the first click was rejected as not visible, so it
did nothing).
"""
import re
import time
from urllib.parse import urljoin

SETTLE_LIMIT = 2.0
SETTLE_INTERVAL = 0.08
SETTLE_REPEATS = 1
READ_ELEMENTS = 80
MAX_READ_FAILURES = 8
HIDDEN_MARKERS = ('NOT_VISIBLE', 'does not intersect the rendered viewport')
COVERED_MARKERS = ('COVERED', 'covered by another element')
TARGET_KEYS = ('ref', 'selector', 'role', 'name', 'label', 'testId', 'textQuery', 'exact')
_LOCATOR_KEYS = ('ref', 'selector', 'role', 'name', 'label', 'testId', 'textQuery')
MENU_WORDS = re.compile(r'main menu|navigation panel|toggle (the )?menu|open menu|show menu|menu principale|navigation|hamburger|\bmenu\b', re.I)


def _tab(values):
    return {} if values.get('tabId') is None else {'tabId': values['tabId']}


def read_page(dispatch, values, elements=READ_ELEMENTS, text=False, response_fields=None):
    args = {**_tab(values), 'text': bool(text), 'maxElements': elements, 'selectors': False}
    if text:
        args['textLimit'] = 600
    if response_fields is not None:
        args['responseFields'] = list(response_fields)
    page = dispatch('read', args)
    return page if isinstance(page, dict) else {}


def visible_elements(page):
    result = []
    for element in page.get('elements') or []:
        if isinstance(element, dict) and element.get('visible', True) is not False and element.get('enabled', True) and element.get('ref'):
            name = element.get('accessibleName') or element.get('text') or element.get('placeholder') or ''
            item = {'ref': element['ref'], 'tag': element.get('tag', ''), 'type': element.get('type', ''),
                    'role': str(element.get('role') or ''),
                    'name': str(name).strip()[:60], 'href': str(element.get('href') or '')[:200]}
            html_name = element.get('name')
            if isinstance(html_name, str) and html_name.strip():
                item['htmlName'] = html_name.strip()[:60]
            result.append(item)
    return result


def settle(dispatch, values, *, need_ready=False, limit=SETTLE_LIMIT,
           repeats=SETTLE_REPEATS, clock=time.monotonic, sleep=time.sleep):
    """Poll until the visible-element count is equal for `repeats` further reads.

    After a URL change (need_ready) the document must also report readyState complete.
    Returns a small evidence dict; never raises.
    """
    start = clock()
    previous, same, count, ready, failures = -1, 0, 0, not need_ready, 0
    while True:
        # Reads start SETTLE_INTERVAL apart: the time a read spends on the
        # network already counts toward the pause before the next read.
        read_started = clock()
        try:
            page = read_page(dispatch, values, response_fields=[])
        except Exception:
            # A document swap can briefly remove the page handler: tolerate a few failed reads.
            page = None
            failures += 1
            if failures >= MAX_READ_FAILURES:
                return {'stable': False, 'elements': count, 'waitedMs': int((clock() - start) * 1000), 'readFailed': True}
        if page is not None:
            failures = 0
            count = len(visible_elements(page))
            ready = not need_ready or page.get('readyState') == 'complete'
            same = same + 1 if count == previous else 0
            previous = count
            if ready and same >= repeats and (count > 0 or same >= 1):
                return {'stable': True, 'elements': count, 'waitedMs': int((clock() - start) * 1000)}
        if clock() - start >= limit:
            return {'stable': False, 'elements': count, 'waitedMs': int((clock() - start) * 1000)}
        pause = SETTLE_INTERVAL - (clock() - read_started)
        if pause > 0:
            sleep(pause)


def is_hidden_error(error):
    text = str(error)
    return any(marker in text for marker in HIDDEN_MARKERS)


def is_covered_error(error):
    text = str(error)
    return any(marker in text for marker in COVERED_MARKERS)


def _same_target(element, wanted):
    return element['name'] == wanted['name'] and element['href'] == wanted['href']


def _find_target(page, values):
    elements = visible_elements(page)
    everything = []
    for element in page.get('elements') or []:
        if isinstance(element, dict) and element.get('ref'):
            name = element.get('accessibleName') or element.get('text') or element.get('placeholder') or ''
            everything.append({'ref': element['ref'], 'tag': element.get('tag', ''), 'type': element.get('type', ''),
                               'name': str(name).strip()[:60], 'href': str(element.get('href') or '')[:200]})
    if values.get('ref'):
        for element in everything:
            if element['ref'] == values['ref']:
                return element, elements
    wanted = values.get('name') or values.get('textQuery')
    if wanted:
        for element in everything:
            if element['name'].lower() == str(wanted).lower() or (not values.get('exact') and str(wanted).lower() in element['name'].lower()):
                return element, elements
    return None, elements


def _menu_button(elements):
    for element in elements:
        if element['tag'] in ('button', 'a', 'div', 'span', 'summary') and MENU_WORDS.search(element['name']):
            if element['tag'] == 'a' and element['href'] and not element['href'].startswith('#'):
                continue
            return element
    return None


def _target_args(values):
    return {k: values[k] for k in TARGET_KEYS if k in values and values[k] is not None}


def _try_scroll_into_view(dispatch, values):
    if not any(values.get(k) is not None for k in _LOCATOR_KEYS):
        return False
    try:
        dispatch('scroll', {**_tab(values), 'mode': 'intoView', 'block': 'center', **_target_args(values)})
        return True
    except Exception:
        return False


def _click_href_or_menu_recovery(run, dispatch, values, first_error, *, clock=time.monotonic, sleep=time.sleep):
    try:
        page = read_page(dispatch, values)
        target, elements = _find_target(page, values)
    except Exception:
        raise first_error
    if target is None:
        raise first_error
    href = target['href']
    if href and not href.startswith('#') and not href.lower().startswith('javascript:'):
        destination = urljoin(page.get('url') or '', href)
        if not destination.lower().startswith(('http://', 'https://')):
            raise first_error
        result = run('navigate', {**_tab(values), 'url': destination, 'waitUntil': 'complete'})
        return result, {'recovery': 'followed_href', 'name': target['name'], 'href': href}
    menu = _menu_button(elements)
    if menu is None:
        raise first_error
    run('click', {**_tab(values), 'ref': menu['ref']})
    settle(dispatch, values, limit=3.0, clock=clock, sleep=sleep)
    page = read_page(dispatch, values)
    again = [e for e in visible_elements(page) if _same_target(e, target)]
    if not again:
        raise first_error
    result = run('click', {**_tab(values), 'ref': again[0]['ref']})
    return result, {'recovery': 'opened_menu_and_clicked', 'menu': menu['name'], 'name': target['name'], 'href': href}


def action_with_scroll_recovery(run, dispatch, op, values, *, auto_scroll=True, clock=time.monotonic, sleep=time.sleep):
    """Run an action, scrolling the target into center view once on NOT_VISIBLE or COVERED errors.

    For clicks that remain hidden (NOT_VISIBLE) after scrolling, falls back to href/menu recovery.
    For COVERED clicks that remain covered after scrolling, re-raises cleanly without opening menus.
    """
    try:
        return run(op, values), None
    except RuntimeError as error:
        hidden = is_hidden_error(error)
        covered = (not hidden) and is_covered_error(error)
        if not (hidden or covered):
            raise
        first_error = error
    if auto_scroll and _try_scroll_into_view(dispatch, values):
        try:
            return run(op, values), {'recovery': 'scrolled_into_view'}
        except RuntimeError as retry_error:
            if not (is_hidden_error(retry_error) or is_covered_error(retry_error)):
                raise
            first_error = retry_error
            covered = is_covered_error(retry_error)
            hidden = is_hidden_error(retry_error)
    if op == 'click' and hidden and not covered:
        return _click_href_or_menu_recovery(run, dispatch, values, first_error, clock=clock, sleep=sleep)
    raise first_error


def click_with_recovery(run, dispatch, values, *, clock=time.monotonic, sleep=time.sleep):
    """run(op, values) performs a full command (with navigation checks); dispatch is raw.

    Tries scrolling the target into view first when hidden; if still hidden, follows
    its link when it has a real href, else opens the main menu and clicks again.
    Returns (result, recovery) where recovery is None when no recovery was needed.
    """
    return action_with_scroll_recovery(run, dispatch, 'click', values, auto_scroll=True, clock=clock, sleep=sleep)


def aria_check_recovery(run, dispatch, values):
    """Run `check`, falling back to clicking ARIA checkbox/switch targets on INVALID_TARGET."""
    try:
        return run('check', values), None
    except RuntimeError as error:
        if 'INVALID_TARGET' not in str(error):
            raise
    wanted = bool(values.get('checked', True))
    target = _target_args(values)
    try:
        inspected = dispatch('inspect', {**_tab(values), **target})
        if isinstance(inspected, dict) and isinstance(inspected.get('checked'), bool) and inspected['checked'] == wanted:
            return {'checked': wanted, 'ariaFallback': True}, {'recovery': 'aria_check'}
    except Exception:
        pass
    dispatch('click', {**_tab(values), **target, 'waitForSettle': True})
    return {'checked': wanted, 'ariaFallback': True}, {'recovery': 'aria_check'}


def _locate_elements(result):
    if isinstance(result, dict):
        return result.get('elements') or []
    return result if isinstance(result, list) else []


def _find_option_case_insensitive(options, wanted):
    needle = str(wanted).strip().lower()
    for opt in options:
        if not isinstance(opt, dict):
            continue
        for field in ('name', 'accessibleName', 'text', 'value'):
            val = opt.get(field)
            if val is not None and str(val).strip().lower() == needle:
                return opt
    return None


def aria_select_recovery(run, dispatch, values):
    """Run `select`, falling back to opening ARIA listbox/combobox and clicking the option."""
    try:
        return run('select', values), None
    except RuntimeError as error:
        if 'INVALID_TARGET' not in str(error) and 'INVALID_VALUE' not in str(error):
            raise
        raw_values = values.get('values')
        wanted = raw_values[0] if isinstance(raw_values, (list, tuple)) and raw_values else values.get('value')
        if wanted is None:
            raise
        target = _target_args(values)
        dispatch('click', {**_tab(values), **target, 'waitForSettle': True})
        all_opts = _locate_elements(dispatch('locate', {**_tab(values), 'role': 'option', 'maxElements': 50}))
        match = _find_option_case_insensitive(all_opts, wanted)
        if not isinstance(match, dict):
            located = _locate_elements(dispatch('locate', {**_tab(values), 'role': 'option', 'name': str(wanted)}))
            match = located[0] if located else None
        if not isinstance(match, dict):
            raise
        option_target = {'ref': match['ref']} if match.get('ref') else ({'selector': match['selector']} if match.get('selector') else None)
        if option_target is None:
            raise
        dispatch('click', {**_tab(values), **option_target, 'waitForSettle': True})
        return {'values': [str(wanted)], 'ariaFallback': True}, {'recovery': 'aria_select'}


def annotate(result, **extra):
    """Attach evidence to dict results; other result shapes are returned unchanged."""
    if isinstance(result, dict) and extra:
        return {**result, **extra}
    return result
