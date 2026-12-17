import os
import tempfile
import unittest
from unittest.mock import patch

import action_cache
import decision_engine
import goal_step
import jev_client
import mcp_server


def _el(ref, name, tag='button', href='', role='', el_type=''):
    return {
        'ref': ref, 'tag': tag, 'role': role or tag, 'type': el_type,
        'accessibleName': name, 'name': name, 'href': href,
        'visible': True, 'enabled': True,
    }


class PrivacyAndRoutingTests(unittest.TestCase):
    def setUp(self):
        decision_engine.clear_cooldowns()

    def test_sensitive_pages_fail_closed_and_private_is_strictly_additive(self):
        sensitive_cases = [
            {},
            {'url': ''},
            {'url': '   file:///etc/passwd'},
            {'url': 'content://media/external/1'},
            {'url': 'ftp://files.example.org/a'},
            {'url': 'data:text/html,secret'},
            {'url': 'blob:https://app.test/1234'},
            {'url': 'http://router/status'},
            {'url': 'http://jira:8080/browse/1'},
            {'url': 'https://intranet.corp/home'},
            {'url': 'https://nas.home.arpa/'},
            {'url': 'http://localhost./api'},
            {'url': 'http://127.1/api'},
            {'url': 'https://box.tail123.ts.net/'},
            {'url': 'https://accounts.google.com/o/oauth2/v2'},
            {'url': 'https://checkout.stripe.com/c/pay/cs_123'},
            {'url': 'https://app.test/#/billing/cards'},
            {'url': 'https://public.test/docs?token=secret123'},
            {'url': 'https://public.test/redirect?next=/admin/billing'},
            {'url': 'https://portal.test/invoice/42'},
            {'url': 'https://app.test/dashboard'},
            {'url': 'https://app.test/orders/9942'},
            {'url': 'https://app.test/sign_in'},
            {'url': 'https://public.test/page', 'elements': [{'type': 'password', 'name': 'Secret'}]},
        ]
        for page in sensitive_cases:
            self.assertTrue(decision_engine.is_sensitive_page(page), msg=f'Expected sensitive: {page}')
            self.assertTrue(decision_engine.is_sensitive_page(page, explicit_private=False), msg=f'Bypassed: {page}')

        # Password element passed via `elements` arg (not inside page dict) must still trigger sensitivity
        self.assertTrue(decision_engine.is_sensitive_page(
            {'url': 'https://public.example.org/'},
            elements=[{'type': 'password', 'name': 'Pass'}],
            explicit_private=False,
        ))
        self.assertTrue(decision_engine.is_sensitive_page(
            {'url': 'https://public.example.org/form'}, fields={'Credit Card Number': '4111'}, explicit_private=False
        ))
        self.assertFalse(decision_engine.is_sensitive_page({'url': 'https://docs.python.org/3/'}))
        self.assertTrue(decision_engine.is_sensitive_page({'url': 'https://docs.python.org/3/'}, explicit_private=True))

    def test_google_payload_strips_query_and_fragment_and_routes_sensitive_to_jev(self):
        sent_to_google = []
        called = []

        def fake_post(url, key, payload, **kw):
            sent_to_google.append(payload)
            return {'answers': {'arrived': {'noul': 0.05}, 'pick': {'choice': 'e0', 'probabilities': {'e0': 0.92}}}, 'usage': {'total_input_tokens': 100}}

        def fake_jev(*a, **kw):
            called.append('jev')
            return {'arrived': {'noul': 0.1}, 'pick': {'choice': 'e0', 'probabilities': {'e0': 0.92}}}, 'jev-1.16.0', {'input_tokens': 90}

        with patch.object(decision_engine, 'resolve_google_key', return_value='gkey'), \
             patch.object(decision_engine, 'jev_available', return_value=True), \
             patch.object(decision_engine, '_post_google_json', side_effect=fake_post):
            decision_engine.decide_step(
                goal='open docs',
                page={'url': 'https://docs.example.org/guide?utm_source=abc#sec1', 'title': 'Guide', 'text': 'hi'},
                elements=[_el('e1', 'Docs', tag='a', href='https://docs.example.org/api?ref=1#top')],
            )
        self.assertEqual(len(sent_to_google), 1)
        self.assertNotIn('utm_source', sent_to_google[0]['input'])
        self.assertNotIn('#sec1', sent_to_google[0]['input'])
        self.assertNotIn('?ref=1', str(sent_to_google[0]['questions']))

        with patch.object(decision_engine, 'google_available', return_value=True), \
             patch.object(decision_engine, 'jev_available', return_value=True), \
             patch.object(decision_engine, '_call_jev_decisions', side_effect=fake_jev):
            res = decision_engine.decide_step(
                goal='sign in',
                page={'url': 'https://accounts.example.org/sign-in', 'title': 'Login', 'text': ''},
                elements=[_el('e1', 'Sign In')],
                private=False,
            )
        self.assertEqual(called, ['jev'])
        self.assertTrue(res['sensitive'])

    def test_large_dom_120_elements_retains_semantic_target_without_dropping(self):
        elements = [_el(f'n{i}', f'Nav Link {i}', tag='a', href=f'https://shop.test/cat/{i}') for i in range(119)]
        elements.insert(85, _el('e_cart', 'View Cart (2)', tag='a', href='https://shop.test/cart'))
        # 120 elements <= MAX_SINGLE_PASS_ELEMENTS (240): zero targets dropped!
        pruned = decision_engine.prune_candidates('go to checkout page', elements)
        self.assertEqual(len(pruned), 120)
        self.assertIn('e_cart', {el['ref'] for _, el in pruned})

    def test_dedupe_and_probability_pooling_prevent_header_footer_softmax_splitting(self):
        elements = [
            _el('h1', 'Scioperi', tag='a', href='https://treniamo.it/scioperi'),
            _el('m1', 'Home', tag='a', href='https://treniamo.it/'),
            _el('f1', 'Scioperi treni', tag='a', href='https://treniamo.it/scioperi?utm_source=footer'),
        ]
        deduped = decision_engine._dedupe_elements(elements)
        # Header and footer pointing to the same canonical href collapse to the first occurrence!
        self.assertEqual([el['ref'] for _, el in deduped], ['h1', 'm1'])
        # Probability pooling merges mass across equivalent destinations when both remain present
        indexed = list(enumerate(elements))
        idx, prob = decision_engine._parse_choice(
            {'choice': 'e0', 'probabilities': {'e0': 0.52, 'e2': 0.45, 'e1': 0.02, 'none': 0.01}},
            indexed,
        )
        self.assertEqual(idx, 0)
        self.assertAlmostEqual(prob, 0.97, places=2)

    def test_calibrated_ensemble_and_usage_merging(self):
        def fake_google(*a, **kw):
            return {'arrived': {'noul': 0.05}, 'pick': {'choice': 'e0', 'probabilities': {'e0': 0.60}}}, 'gemini-decision-2', {'total_input_tokens': 120}
        def fake_jev(*a, **kw):
            return {'arrived': {'noul': 0.05}, 'pick': {'choice': 'e0', 'probabilities': {'e0': 0.72}}}, 'jev-1.16.0', {'input_tokens': 130}

        with patch.object(decision_engine, 'google_available', return_value=True), \
             patch.object(decision_engine, 'jev_available', return_value=True), \
             patch.object(decision_engine, '_call_google_decisions', side_effect=fake_google), \
             patch.object(decision_engine, '_call_jev_decisions', side_effect=fake_jev):
            res = decision_engine.decide_step(
                goal='open docs',
                page={'url': 'https://docs.example.org/', 'title': 'Docs', 'text': ''},
                elements=[_el('e1', 'Documentation', tag='a', href='/docs')],
            )
        self.assertEqual(res['pick_index'], 0)
        self.assertGreaterEqual(res['pick_probability'], 0.70)
        self.assertEqual(res['usage']['total_input_tokens'], 250)

        def weak(*a, **kw):
            return {'arrived': {'noul': 0.05}, 'pick': {'choice': 'e0', 'probabilities': {'e0': 0.56}}}, 'm', {'total_input_tokens': 50}
        with patch.object(decision_engine, 'google_available', return_value=True), \
             patch.object(decision_engine, 'jev_available', return_value=True), \
             patch.object(decision_engine, '_call_google_decisions', side_effect=weak), \
             patch.object(decision_engine, '_call_jev_decisions', side_effect=weak):
            res_weak = decision_engine.decide_step(
                goal='open docs',
                page={'url': 'https://docs.example.org/', 'title': 'Docs', 'text': ''},
                elements=[_el('e1', 'Documentation', tag='a', href='/docs')],
            )
        self.assertLess(res_weak['pick_probability'], 0.70)

    def test_key_cache_invalidates_immediately_on_chmod_0644(self):
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, 'key')
            with open(p, 'w') as fh:
                fh.write('GOOGLE_INTERACTIONS_API_KEY="prefkey"\n')
            os.chmod(p, 0o600)
            with patch.dict(os.environ, {'BROWSER_BRIDGE_GOOGLE_KEY_FILE': p}, clear=False):
                for k in ('BROWSER_BRIDGE_GOOGLE_DECISIONS_KEY', 'GOOGLE_INTERACTIONS_API_KEY', 'GEMINI_API_KEY'):
                    os.environ.pop(k, None)
                self.assertEqual(decision_engine.resolve_google_key(), 'prefkey')
                os.chmod(p, 0o644)
                with self.assertRaises(decision_engine.DecisionUnavailable):
                    decision_engine.resolve_google_key()

            jp = os.path.join(td, 'jev')
            with open(jp, 'w') as fh:
                fh.write('TYPESAFE_API_KEY="jkey"\n')
            os.chmod(jp, 0o600)
            with patch.dict(os.environ, {'BROWSER_BRIDGE_JEV_KEY_FILE': jp}, clear=False):
                os.environ.pop('BROWSER_BRIDGE_JEV_KEY', None)
                self.assertEqual(jev_client.resolve_key(), 'jkey')
                os.chmod(jp, 0o644)
                with self.assertRaises(jev_client.JevUnavailable):
                    jev_client.resolve_key()

    def test_visual_locate_fails_closed_without_viewport(self):
        with patch.object(decision_engine, 'jev_available', return_value=True):
            loc, conf = decision_engine.visual_locate('click play', {'url': 'https://g.test/'}, 'AA==')
        self.assertIsNone(loc)
        self.assertEqual(conf, 0.0)


class ActionCacheAndGoalTests(unittest.TestCase):
    def test_action_cache_uses_exact_canonical_url_and_prevents_id_or_query_collisions(self):
        cache = action_cache.ActionCache()
        el = {'ref': 'e1', 'name': 'Next', 'tag': 'button', 'href': ''}
        cache.put('https://app.test/items/123?id=1#step1', 'go next', el, dest_url='https://app.test/items/456')
        live = [_el('e2', 'Next', tag='button')]
        # Only tracking params (utm_*) normalize away -> exact match hits
        self.assertEqual(cache.get('https://app.test/items/123?id=1&utm_source=x#step1', 'go next', live), 0)
        # Distinct ID, query param, or hash MUST NOT collide!
        self.assertIsNone(cache.get('https://app.test/items/456?id=1#step1', 'go next', live))
        self.assertIsNone(cache.get('https://app.test/items/123?id=2#step1', 'go next', live))
        self.assertIsNone(cache.get('https://app.test/items/123?id=1#step2', 'go next', live))

    def test_provider_local_runs_deterministic_without_calling_remote_api(self):
        pages = [
            {'url': 'https://docs.example.org/', 'title': 'Home', 'text': 'Start', 'elements': [_el('e1', 'Guides', tag='a', href='/guides')]},
            {'url': 'https://docs.example.org/guides', 'title': 'Guides', 'text': 'All guides', 'elements': [_el('e2', 'Intro', tag='a')]},
        ]
        st = {'i': 0}
        def read_fn(op, args): return dict(pages[st['i']])
        def run_fn(op, values):
            if op == 'click': st['i'] = 1
            return {'ok': True}

        with patch.object(decision_engine, 'decide_step', side_effect=AssertionError('Must not call remote API')):
            res = goal_step.run_goal(
                run_fn, read_fn,
                {'tabId': 1, 'goal': 'click Guides', 'skipArrivalCheck': True, 'provider': 'local'},
                cache=action_cache.ActionCache(),
            )
        self.assertEqual(res['reason'], 'local_step_complete')
        self.assertEqual(res['url'], 'https://docs.example.org/guides')
        self.assertEqual(res['path'][0]['how'], 'deterministic')

    def test_goal_never_replays_failed_submit_click_and_refreshes_post_fill_page(self):
        calls = []
        pages = [
            {'url': 'https://shop.test/form', 'title': 'Form', 'text': 'Fill', 'elements': [_el('i1', 'Name', tag='input', role='textbox'), _el('b1', 'Submit')]},
            {'url': 'https://shop.test/done', 'title': 'Done', 'text': 'Saved!', 'elements': [_el('e_ok', 'Home', tag='a')]},
        ]
        st = {'i': 0}
        def read_fn(op, args): return dict(pages[st['i']])
        def fail_submit_run(op, values):
            calls.append(op)
            if op == 'batch':
                return {'results': [{'op': 'fill', 'result': {'ok': True}}], 'completed': 1, 'error': {'index': 1, 'code': 'TIMEOUT', 'message': 'submit timed out'}}
            return {'ok': True}

        class FormEngine:
            def available(self): return True
            def decide_step(self, **kw):
                return {'provider': 'm', 'sensitive': True, 'field_picks': {'Name': (0, 0.95)}, 'submit_index': 1, 'submit_probability': 0.95}

        res = goal_step.run_goal(
            fail_submit_run, read_fn,
            {'tabId': 1, 'goal': 'submit', 'fields': {'Name': 'Ada'}, 'submit': True},
            jev=FormEngine(), cache=action_cache.ActionCache(),
        )
        self.assertEqual(res['reason'], 'form_fill_error')
        # Submit click must NEVER be replayed after batch TIMEOUT!
        self.assertEqual(calls, ['batch'])

        # Successful fill (submit=False) must return post-fill `after` page URL/title
        def ok_run(op, values):
            st['i'] = 1
            return {'results': [{'op': 'fill', 'result': {'ok': True}}], 'completed': 1}
        res_ok = goal_step.run_goal(
            ok_run, read_fn,
            {'tabId': 1, 'goal': 'fill name', 'fields': {'Name': 'Ada'}, 'submit': False},
            jev=FormEngine(), cache=action_cache.ActionCache(),
        )
        self.assertEqual(res_ok['state'], 'arrived')
        self.assertEqual(res_ok['url'], 'https://shop.test/done')
        self.assertEqual(res_ok['title'], 'Done')


class StaleRefAndFusedMacroSafetyTests(unittest.TestCase):
    def setUp(self):
        action_cache.REF_INDEX.clear()
        mcp_server._UNSUPPORTED_WAIT_FOR_SETTLE.clear()

    def test_stale_ref_requires_matching_url_doc_and_frame_and_fails_closed_when_provenance_missing(self):
        # Empty url + documentId must NOT be stored or recovered
        action_cache.REF_INDEX.remember('dev', 3, {'elements': [_el('r0', 'Confirm')]}, frame_id=0)
        self.assertIsNone(action_cache.REF_INDEX.lookup('dev', 3, 'r0', frame_id=0))

        # Frame-scoped same-URL recovery works only for matching frameId
        action_cache.REF_INDEX.remember('dev', 3, {'url': 'https://app.test/a', 'documentId': 'd1', 'elements': [_el('r_old', 'Publish', role='button')]}, frame_id=2)
        self.assertIsNone(action_cache.REF_INDEX.lookup('dev', 3, 'r_old', frame_id=0))
        self.assertIsNotNone(action_cache.REF_INDEX.lookup('dev', 3, 'r_old', frame_id=2))

        def fake_run(url, token, device, op, values, **kw):
            if op == 'click' and values.get('ref') == 'r_old':
                raise RuntimeError('STALE_REFERENCE: disconnected')
            if op == 'locate':
                self.assertEqual(values.get('frameId'), 2)
                return {'url': 'https://app.test/a', 'documentId': 'd1', 'elements': [_el('r_new', 'Publish', role='button')]}
            if op == 'click' and values.get('ref') == 'r_new':
                return {'ok': True, 'effect': 'dom_changed', 'pageSettle': {'stable': True}}
            raise AssertionError(op)

        with patch('mcp_server.run_command', side_effect=fake_run):
            res = mcp_server.execute_browser_command('http://127.0.0.1:8766', 'tok', 'dev', 'click', {'tabId': 3, 'frameId': 2, 'ref': 'r_old'})
        self.assertEqual(res['autoRecovery']['recovery'], 'stale_ref_relocated')

    def test_act_and_observe_does_not_fuse_read_after_navigating_click(self):
        calls = []
        class Broker:
            def handle(self, path, data):
                calls.append((data['op'], data.get('args')))
                if data['op'] == 'batch':
                    return {'state': 'done', 'result': {'results': [{'op': s['op'], 'result': {'ok': True}} for s in data['args']['steps']], 'completed': len(data['args']['steps'])}}
                return {'state': 'done', 'result': {'url': 'https://a.test/next', 'title': 'Next', 'documentId': 'd2', 'elements': []}}

        with patch.object(mcp_server, 'LOCAL_BROKER', Broker()), \
             patch.dict(os.environ, {'BROWSER_BRIDGE_TOKEN': 'tok'}):
            resp = mcp_server.handle({'method': 'tools/call', 'params': {
                'name': 'browser_macro',
                'arguments': {
                    'device': 'dev', 'macro': 'act_and_observe',
                    'args': {'tabId': 1, 'actions': [{'op': 'fill', 'args': {'selector': '#q', 'value': 'hi'}}, {'op': 'click', 'args': {'selector': '#go'}}]},
                },
            }})
        self.assertFalse(resp.get('isError'))
        # Because `click` can navigate, trailing `read` MUST be separate (not fused inside batch!)
        self.assertEqual([op for op, _ in calls], ['batch', 'read'])
        self.assertEqual([s['op'] for s in calls[0][1]['steps']], ['fill', 'click'])

    def test_semantic_fill_form_macro_stops_after_single_fill_submit_step(self):
        step_calls = []
        class Broker:
            def handle(self, path, data):
                op = data['op']
                step_calls.append(op)
                if op == 'read':
                    return {'state': 'done', 'result': {'url': 'https://docs.example.org/f', 'title': 'F', 'text': 'Form', 'elements': [_el('i1', 'Name', tag='input', role='textbox'), _el('b1', 'Save', tag='button'), _el('a1', 'Unrelated Link', tag='a', href='/other')]}}
                if op == 'batch':
                    return {'state': 'done', 'result': {'results': [{'op': s['op'], 'result': {'ok': True}} for s in data['args']['steps']], 'completed': len(data['args']['steps'])}}
                return {'state': 'done', 'result': {'ok': True}}

        fake_dec = {'provider': 'gemini-decision-2', 'field_picks': {'Name': (0, 0.99)}, 'submit_index': 1, 'submit_probability': 0.99, 'pick_index': 2, 'pick_probability': 0.99}
        with patch.object(mcp_server, 'LOCAL_BROKER', Broker()), \
             patch.dict(os.environ, {'BROWSER_BRIDGE_TOKEN': 'tok'}), \
             patch.object(decision_engine, 'available', return_value=True), \
             patch.object(decision_engine, 'decide_step', return_value=fake_dec):
            resp = mcp_server.handle({'method': 'tools/call', 'params': {
                'name': 'browser_macro',
                'arguments': {'device': 'dev', 'macro': 'fill_form', 'args': {'tabId': 1, 'fields': {'Name': 'Ada'}, 'submit': True}},
            }})
        self.assertFalse(resp.get('isError'))
        # Must NOT continue clicking unrelated links after fill+submit!
        self.assertEqual(step_calls, ['read', 'batch', 'read'])


if __name__ == '__main__':
    unittest.main()
