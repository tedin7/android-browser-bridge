"""In-memory LRU Action Cache & Stale-Ref Recovery Table (zero disk persistence, zero secrets).

1. ActionCache: caches verified URL-changing goal -> element hops ONLY after a journey reaches
   `arrived`, keyed by exact canonical URL (stripping only tracking query parameters like utm_*)
   so distinct resource IDs, query params, and hash fragments NEVER collide with terminal pages.
2. RefIndex: tracks recently observed (device, tabId, frameId, ref) -> (url, documentId, name, role, tag)
   without inheriting stale URLs across commands, so STALE_REFERENCE recovery fails closed on
   missing provenance, cross-URL navigation, or cross-frame mismatches.
"""
from collections import OrderedDict
import re
import threading
import time
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

_WS_RE = re.compile(r'\s+')
_TRACKING_PARAMS = frozenset({
    'utm_source', 'utm_medium', 'utm_campaign', 'utm_term', 'utm_content',
    'fbclid', 'gclid', 'mc_cid', 'mc_eid',
})


def normalize_url_pattern(url):
    """Return (origin, exact_canonical_route) preserving path IDs, non-tracking query params & fragments."""
    if not isinstance(url, str) or not url.strip():
        return ('', '')
    try:
        parts = urlsplit(url.strip())
    except ValueError:
        return ('', '')
    if not parts.netloc:
        return ('', '')
    origin = f'{parts.scheme.lower()}://{parts.netloc.lower()}'
    path = parts.path or '/'
    query = ''
    if parts.query:
        kept = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if k.lower() not in _TRACKING_PARAMS]
        kept.sort()
        query = urlencode(kept, doseq=True)
    route = urlunsplit(('', '', path, query, parts.fragment or ''))
    return (origin, route)


def normalize_goal(goal):
    return _WS_RE.sub(' ', str(goal or '').strip().lower())


class ActionCache:
    """Bounded thread-safe LRU cache of verified non-terminal URL-changing goal hops."""

    def __init__(self, max_entries=512, ttl_seconds=1800.0, clock=time.monotonic):
        self.max_entries = max_entries
        self.ttl_seconds = ttl_seconds
        self._clock = clock
        self._entries = OrderedDict()
        self._lock = threading.Lock()
        self.hits = 0
        self.misses = 0

    def _key(self, url, goal, scope=''):
        origin, route = normalize_url_pattern(url)
        return (str(scope or ''), origin, route, normalize_goal(goal))

    def get_entry(self, url, goal, elements, *, scope=''):
        """Return (matching_index, meta_dict) if verified cached hop matches uniquely, else None."""
        key = self._key(url, goal, scope=scope)
        if not key[1] or not key[3]:
            return None
        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                self.misses += 1
                return None
            if entry['expires'] <= self._clock():
                self._entries.pop(key, None)
                self.misses += 1
                return None
            self._entries.move_to_end(key)
            sig = entry['sig']
            meta = {
                'dest_pattern': entry.get('dest_pattern'),
                'terminal': bool(entry.get('terminal')),
                'arrived_prob': entry.get('arrived_prob'),
            }
        matches = []
        for idx, el in enumerate(elements):
            if (
                str(el.get('name') or '').strip() == sig['name']
                and str(el.get('tag') or '').lower() == sig['tag']
                and (not sig['href_route'] or normalize_url_pattern(el.get('href') or '')[1] == sig['href_route'])
            ):
                matches.append(idx)
        if len(matches) == 1:
            with self._lock:
                self.hits += 1
            return matches[0], meta
        with self._lock:
            self.misses += 1
        return None

    def get(self, url, goal, elements, *, scope=''):
        """Return matching index in `elements` if verified non-terminal cached hop matches uniquely."""
        hit = self.get_entry(url, goal, elements, scope=scope)
        return hit[0] if hit is not None else None

    def put(self, url, goal, element, *, expect_url_change=True, dest_url=None, terminal=False, arrived_prob=None, scope=''):
        """Record a verified URL-changing hop. Never stores hops where source == destination."""
        key = self._key(url, goal, scope=scope)
        if not key[1] or not key[3] or not isinstance(element, dict) or not expect_url_change:
            return
        dest_pat = normalize_url_pattern(dest_url) if dest_url is not None else None
        if dest_pat is not None and dest_pat == normalize_url_pattern(url):
            return
        name = str(element.get('name') or '').strip()
        if not name:
            return
        sig = {
            'name': name,
            'tag': str(element.get('tag') or '').lower(),
            'href_route': normalize_url_pattern(element.get('href') or '')[1] if element.get('href') else '',
        }
        is_terminal = bool(terminal and dest_pat is not None and dest_pat[1])
        with self._lock:
            self._entries[key] = {
                'sig': sig,
                'dest_pattern': dest_pat if (dest_pat and dest_pat[1]) else None,
                'terminal': is_terminal,
                'arrived_prob': float(arrived_prob) if (is_terminal and isinstance(arrived_prob, (int, float)) and not isinstance(arrived_prob, bool)) else None,
                'expires': self._clock() + self.ttl_seconds,
            }
            self._entries.move_to_end(key)
            while len(self._entries) > self.max_entries:
                self._entries.popitem(last=False)

    def invalidate(self, url, goal, *, scope=''):
        key = self._key(url, goal, scope=scope)
        with self._lock:
            self._entries.pop(key, None)

    def clear(self):
        with self._lock:
            self._entries.clear()
            self.hits = 0
            self.misses = 0


class RefIndex:
    """Bounded per-(device, tabId, frameId) element metadata table for fail-closed STALE_REFERENCE recovery."""

    def __init__(self, max_tabs=64, max_refs_per_tab=200, ttl_seconds=300.0, clock=time.monotonic):
        self.max_tabs = max_tabs
        self.max_refs_per_tab = max_refs_per_tab
        self.ttl_seconds = ttl_seconds
        self._clock = clock
        self._tabs = OrderedDict()
        self._lock = threading.Lock()

    def remember(self, device, tab_id, result, *, frame_id=None):
        if not device or not isinstance(tab_id, int) or isinstance(tab_id, bool) or not isinstance(result, dict):
            return
        elements = result.get('elements')
        if not isinstance(elements, list) or not elements:
            return
        url = str(result.get('url') or '').strip()
        doc_id = str(result.get('documentId') or '').strip()
        # Never inherit stale URL/doc_id when a response omits provenance; only record verifiable provenance.
        if not url and not doc_id:
            return
        eff_frame = result.get('frameId') if frame_id is None else frame_id
        refs = {}
        for el in elements[:self.max_refs_per_tab]:
            if not isinstance(el, dict):
                continue
            ref = el.get('ref')
            if not isinstance(ref, str) or not ref:
                continue
            name = (el.get('accessibleName') or el.get('name') or el.get('text') or '').strip()
            role = (el.get('role') or '').strip()
            tag = (el.get('tag') or el.get('tagName') or '').strip().lower()
            if name or role:
                refs[ref] = {
                    'name': name[:120], 'role': role, 'tag': tag,
                    'url': url, 'documentId': doc_id, 'frameId': eff_frame,
                }
        if not refs:
            return
        key = (device, tab_id, eff_frame)
        with self._lock:
            existing = self._tabs.get(key)
            same_page = bool(
                existing
                and ((url and existing['url'] == url) or (doc_id and existing['documentId'] == doc_id))
            )
            if same_page:
                merged = dict(existing['refs'])
                merged.update(refs)
                if len(merged) > self.max_refs_per_tab:
                    merged = dict(list(merged.items())[-self.max_refs_per_tab:])
                refs = merged
            self._tabs[key] = {
                'url': url or (existing['url'] if same_page else ''),
                'documentId': doc_id or (existing['documentId'] if same_page else ''),
                'refs': refs,
                'expires': self._clock() + self.ttl_seconds,
            }
            self._tabs.move_to_end(key)
            while len(self._tabs) > self.max_tabs:
                self._tabs.popitem(last=False)

    def lookup(self, device, tab_id, ref, *, frame_id=None):
        if not device or not isinstance(tab_id, int) or isinstance(tab_id, bool) or not isinstance(ref, str) or not ref:
            return None
        key = (device, tab_id, frame_id)
        with self._lock:
            entry = self._tabs.get(key)
            if entry is None:
                return None
            if entry['expires'] <= self._clock():
                self._tabs.pop(key, None)
                return None
            meta = entry['refs'].get(ref)
            return dict(meta) if meta else None

    def clear(self):
        with self._lock:
            self._tabs.clear()


ACTION_CACHE = ActionCache()
REF_INDEX = RefIndex()
