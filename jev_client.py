"""Fast Jev (TypeSafe systemone) client with HTTP/1.1 keep-alive, multi-question batching & visual box grounding.

The key comes from the environment or from a private (0600, owner-only) file.
It is never logged, returned or placed in an error message. Without a key every
function raises JevUnavailable and callers fall back to the calling model.
"""
import http.client
import json
import os
import socket
import ssl
import stat
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

ENDPOINT = 'https://api.typesafe.ai/v1/systemone'
MODEL = os.environ.get('BROWSER_BRIDGE_JEV_MODEL', 'jev-1.16.0')
KEY_ENV = 'BROWSER_BRIDGE_JEV_KEY'
KEY_FILE_ENV = 'BROWSER_BRIDGE_JEV_KEY_FILE'
# Same files that Subtask reads, so one key serves both; read in place, never copied.
DEFAULT_KEY_FILES = ('~/.config/subtask/jev/jev-key', '~/.config/typesafe/api-key', '~/.config/subtask/env')
KEY_NAME = 'TYPESAFE_API_KEY'
MAX_KEY_FILE = 16384
MAX_CHOICE_OPTIONS = 254  # API cap is 255 including 'none'

_TLS_CONTEXT = ssl.create_default_context()
_CONN_LOCAL = threading.local()
_KEY_CACHE_LOCK = threading.Lock()
_KEY_CACHE = None  # (sig, key)


class JevUnavailable(RuntimeError):
    pass


def _read_private(path):
    path = Path(path).expanduser()
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    except OSError:
        return None
    try:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077 or info.st_size > MAX_KEY_FILE:
            return None
        return os.read(descriptor, MAX_KEY_FILE).decode('utf-8', 'replace')
    finally:
        os.close(descriptor)


def _from_text(text):
    """A file holds either the bare key or NAME=value lines."""
    lines = [line.strip() for line in text.splitlines() if line.strip() and not line.strip().startswith('#')]
    for line in lines:
        name, sep, value = line.removeprefix('export ').partition('=')
        if sep and name.strip() == KEY_NAME:
            return value.strip().strip('"').strip("'")
    if len(lines) == 1 and '=' not in lines[0]:
        return lines[0]
    return None


def resolve_key(environ=None):
    global _KEY_CACHE
    use_cache = environ is None
    environ = os.environ if environ is None else environ
    key = (environ.get(KEY_ENV) or '').strip()
    if not key:
        configured = environ.get(KEY_FILE_ENV)
        paths = [configured] if configured else list(DEFAULT_KEY_FILES)
        if use_cache:
            for path in paths:
                expanded = Path(path).expanduser()
                try:
                    st = os.stat(expanded, follow_symlinks=False)
                except OSError:
                    continue
                sig = (str(expanded), st.st_dev, st.st_ino, st.st_mtime_ns, st.st_ctime_ns, st.st_size, st.st_mode, st.st_uid)
                if not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid() or (st.st_mode & 0o077) or st.st_size > MAX_KEY_FILE:
                    continue
                with _KEY_CACHE_LOCK:
                    if _KEY_CACHE is not None and _KEY_CACHE[0] == sig:
                        key = _KEY_CACHE[1]
                        break
                text = _read_private(path)
                key = _from_text(text) if text else None
                if key:
                    with _KEY_CACHE_LOCK:
                        _KEY_CACHE = (sig, key)
                    break
        else:
            for path in paths:
                text = _read_private(path)
                key = _from_text(text) if text else None
                if key:
                    break
    if not key or any(c.isspace() or not c.isprintable() for c in key):
        raise JevUnavailable('Jev key not configured')
    return key


def available(environ=None):
    try:
        resolve_key(environ)
        return True
    except JevUnavailable:
        return False


def _post_keepalive(url, body, headers, timeout):
    """Persistent TLS keep-alive POST with TCP_NODELAY and 1 stale-socket reconnect."""
    parts = urlsplit(url)
    host = parts.hostname
    port = parts.port or (443 if parts.scheme == 'https' else 80)
    req_path = parts.path + (('?' + parts.query) if parts.query else '')
    pool = getattr(_CONN_LOCAL, 'pool', None)
    if pool is None:
        pool = {}
        _CONN_LOCAL.pool = pool
    key = (parts.scheme, host, port)
    send_headers = {**headers, 'Connection': 'keep-alive'}
    for attempt in range(2):
        entry = pool.get(key)
        reused = bool(entry and (time.monotonic() - entry[1]) < 45.0)
        conn = entry[0] if reused else None
        if entry and conn is None:
            try:
                entry[0].close()
            except OSError:
                pass
        if conn is None:
            if parts.scheme == 'https':
                conn = http.client.HTTPSConnection(host, port, timeout=timeout, context=_TLS_CONTEXT)
            else:
                conn = http.client.HTTPConnection(host, port, timeout=timeout)
        conn.timeout = timeout
        try:
            if conn.sock is None:
                conn.connect()
                try:
                    conn.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                except OSError:
                    pass
            conn.request('POST', req_path, body=body, headers=send_headers)
            resp = conn.getresponse()
            raw = resp.read()
            keep_socket = (resp.status < 500) and not getattr(resp, 'will_close', False)
            if keep_socket:
                pool[key] = (conn, time.monotonic())
            else:
                conn.close()
                pool.pop(key, None)
            if resp.status == 200:
                return json.loads(raw)
            raise urllib.error.HTTPError(url, resp.status, resp.reason, resp.headers, None)
        except urllib.error.HTTPError:
            raise
        except (OSError, http.client.HTTPException):
            try:
                conn.close()
            except OSError:
                pass
            pool.pop(key, None)
            if reused and attempt == 0:
                continue
            raise
    raise JevUnavailable('Jev request failed')


def ask(state, questions, *, opener=None, sleep=time.sleep, environ=None, timeout=30,
        model=None, assets=None, extra_headers=None):
    """POST one systemone request; retry only on 503/429. Returns the parsed JSON body."""
    key = resolve_key(environ)
    payload = {'model': model or MODEL, 'state': state, 'questions': questions}
    if assets:
        payload['assets'] = assets
    body = json.dumps(payload, ensure_ascii=False, separators=(',', ':')).encode()
    headers = {
        'Authorization': 'Bearer ' + key,
        'Content-Type': 'application/json',
        'Cache-Control': 'no-store',
    }
    if extra_headers:
        headers.update(extra_headers)
    for attempt in range(3):
        try:
            if opener is None:
                return _post_keepalive(ENDPOINT, body, headers, timeout)
            request = urllib.request.Request(ENDPOINT, data=body, headers=headers)
            with opener(request, timeout=timeout) as response:
                return json.loads(response.read())
        except urllib.error.HTTPError as error:
            if error.code not in (503, 429) or attempt == 2:
                raise JevUnavailable('Jev request failed: HTTP %s' % error.code) from None
            sleep(0.5 * (attempt + 1))
        except (OSError, ValueError, http.client.HTTPException):
            raise JevUnavailable('Jev request failed') from None
    raise JevUnavailable('Jev request failed')


def choose(state, instructions, criteria, **options):
    """Return (choice, probability) for one choice question; probability is the top one."""
    answers = ask(state, {'pick': {'type': 'choice', 'instructions': instructions, 'criteria': criteria}}, **options)
    answer = (answers.get('answers') or {}).get('pick') or {}
    probabilities = answer.get('probabilities') or {}
    return answer.get('choice'), (max(probabilities.values()) if probabilities else float(answer.get('confidence') or 0.0))


def yes_probability(state, instructions, **options):
    answers = ask(state, {'q': {'type': 'noul', 'instructions': instructions}}, **options)
    value = ((answers.get('answers') or {}).get('q') or {}).get('noul')
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise JevUnavailable('Jev answer malformed')
    return float(value)


def locate_box(state, instructions, *, image_base64, image_format='jpeg', **options):
    """Visual grounding via Jev box primitive. Returns (box_dict, confidence) or (None, 0.0)."""
    asset_key = 'img_viewport'
    st = {**(state if isinstance(state, dict) else {}), 'screenshot': asset_key}
    assets = {asset_key: {'type': 'image', 'data_base64': image_base64, 'format': image_format}}
    extra_headers = {**(options.pop('extra_headers', None) or {}), 'TypeSafe-Danger-Zone-Images': 'true'}
    answers = ask(
        st,
        {'target_box': {'type': 'box', 'instructions': instructions}},
        assets=assets,
        extra_headers=extra_headers,
        **options,
    )
    ans = (answers.get('answers') or {}).get('target_box') or {}
    box = ans.get('box')
    conf = float(ans.get('confidence') or 0.0)
    if not isinstance(box, dict):
        return None, 0.0
    try:
        top, bottom = float(box['top']), float(box['bottom'])
        left, right = float(box['left']), float(box['right'])
    except (KeyError, TypeError, ValueError):
        return None, 0.0
    if not (0.0 <= left <= right <= 1.0 and 0.0 <= top <= bottom <= 1.0):
        return None, 0.0
    return {
        'top': top, 'bottom': bottom, 'left': left, 'right': right,
        'cx': (left + right) / 2.0, 'cy': (top + bottom) / 2.0,
    }, conf
