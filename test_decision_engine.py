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

    def test_custom_sensitive_domains_via_env_and_private_file_route_to_zdr(self):
        env = {'BROWSER_BRIDGE_SENSITIVE_DOMAINS': 'myprivate.example, *.ops.example.net'}
        self.assertTrue(decision_engine.is_sensitive_page({'url': 'https://myprivate.example/'}, explicit_private=False, environ=env))
        self.assertTrue(decision_engine.is_sensitive_page({'url': 'https://sub.myprivate.example/home'}, explicit_private=False, environ=env))
        self.assertTrue(decision_engine.is_sensitive_page({'url': 'https://panel.ops.example.net/'}, explicit_private=False, environ=env))
        # Prefix-collision domain must NOT falsely match
        self.assertFalse(decision_engine.is_sensitive_page({'url': 'https://notmyprivate.example/'}, environ=env))

        with tempfile.TemporaryDirectory() as td:
            df = os.path.join(td, 'sensitive-domains')
            with open(df, 'w') as fh:
                fh.write('# Custom private root domains\ncustom-hub.example\n*.fleet.example.org\n')
            os.chmod(df, 0o600)
            fenv = {'BROWSER_BRIDGE_SENSITIVE_DOMAINS_FILE': df}
            self.assertTrue(decision_engine.is_sensitive_page({'url': 'https://app.custom-hub.example/'}, explicit_private=False, environ=fenv))
            self.assertTrue(decision_engine.is_sensitive_page({'url': 'https://a.fleet.example.org/'}, environ=fenv))
            self.assertFalse(decision_engine.is_sensitive_page({'url': 'https://docs.python.org/3/'}, environ=fenv))
            # World-readable file (0644) is ignored fail-safe like key files
            os.chmod(df, 0o644)
            self.assertFalse(decision_engine.is_sensitive_page({'url': 'https://app.custom-hub.example/'}, environ=fenv))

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

    def test_batch_form_submit_exits_cleanly_without_reclicking_form_inputs(self):
        calls = []
        pages = [
            {
                'url': 'https://developer.atlassian.com/console/myapps/a1/manage/distribution',
                'title': 'Distribution', 'readyState': 'complete', 'text': 'Edit distribution fields',
                'elements': [
                    _el('i1', 'Company/Department*', tag='input', role='textbox'),
                    _el('b1', 'Save changes', tag='button'),
                ],
            },
            {
                'url': 'https://developer.atlassian.com/console/myapps/a1/manage/distribution',
                'title': 'Distribution', 'readyState': 'complete', 'text': 'Changes saved. Sharing with anyone.',
                'elements': [
                    _el('i1', 'Company/Department*', tag='input', role='textbox'),
                    _el('b1', 'Save changes', tag='button'),
                ],
            },
        ]
        st = {'i': 0}
        def read_fn(op, args): return dict(pages[st['i']])
        def run_fn(op, values):
            calls.append(op)
            if op == 'batch':
                st['i'] = 1
                return {'results': [{'op': 'fill', 'result': {'ok': True}}, {'op': 'click', 'result': {'ok': True}}], 'completed': 2}
            raise AssertionError('Must not loop into extra click after batch submit!')

        class SubmitEngine:
            def __init__(self, sensitive=True):
                self.sensitive = sensitive
            def available(self): return True
            def decide_step(self, **kw):
                return {
                    'provider': 'jev-1.16.0' if self.sensitive else 'gemini-decision-2',
                    'sensitive': self.sensitive,
                    'field_picks': {'Company/Department': (0, 0.99)},
                    'submit_index': 1, 'submit_probability': 0.99,
                    'pick_index': 0, 'pick_probability': 0.87,
                }

        # Sensitive page: stops cleanly without re-clicking inputs AND omits textStart
        res = goal_step.run_goal(
            run_fn, read_fn,
            {'tabId': 1, 'goal': 'Fill Company and Save changes', 'fields': {'Company/Department': 'Microfactory'}, 'submit': True},
            jev=SubmitEngine(sensitive=True), cache=action_cache.ActionCache(),
        )
        self.assertEqual(res['state'], 'arrived')
        self.assertEqual(res['steps'], 1)
        self.assertEqual(calls, ['batch'])
        self.assertNotIn('textStart', res)

        # Public page: attaches textStart confirmation for local caller
        st['i'] = 0
        calls.clear()
        res_pub = goal_step.run_goal(
            run_fn, read_fn,
            {'tabId': 1, 'goal': 'Fill Company and Save changes', 'fields': {'Company/Department': 'Microfactory'}, 'submit': True},
            jev=SubmitEngine(sensitive=False), cache=action_cache.ActionCache(),
        )
        self.assertEqual(res_pub['state'], 'arrived')
        self.assertIn('Changes saved', res_pub.get('textStart', ''))

        # New client-side validation error on same URL -> handover('form_validation_error'), NOT false arrived!
        pages[1] = {**pages[1], 'text': 'Company/Department field is required. Please enter a valid value.'}
        st['i'] = 0
        calls.clear()
        res_val = goal_step.run_goal(
            run_fn, read_fn,
            {'tabId': 1, 'goal': 'Fill Company and Save changes', 'fields': {'Company/Department': ''}, 'submit': True},
            jev=SubmitEngine(sensitive=False), cache=action_cache.ActionCache(),
        )
        self.assertEqual(res_val['state'], 'needs_decision')
        self.assertEqual(res_val['reason'], 'form_validation_error')

    def test_completed_steps_sanitized_for_google_and_forwarded_to_providers(self):
        sent_google = []
        sent_jev = []
        steps_history = [
            {'click': 'Profile alice@example.com'},
            {'filled': ['Password', 'Company'], 'submit': 'Save https://app.test/x?token=secret'},
        ]

        def fake_post(url, key, payload, **kw):
            sent_google.append(payload)
            return {'answers': {'arrived': {'noul': 0.1}, 'pick': {'choice': 'e0', 'probabilities': {'e0': 0.95}}}, 'usage': {'total_input_tokens': 80}}

        def fake_jev_ask(state, questions, **kw):
            sent_jev.append(state)
            return {'model': 'jev-1.16.0', 'answers': {'arrived': {'noul': 0.1}, 'pick': {'choice': 'e0', 'probabilities': {'e0': 0.95}}}, 'usage': {'input_tokens': 80}}

        with patch.object(decision_engine, 'resolve_google_key', return_value='gkey'), \
             patch.object(decision_engine, 'jev_available', return_value=False), \
             patch.object(decision_engine, '_post_google_json', side_effect=fake_post):
            decision_engine.decide_step(
                goal='click Next',
                page={'url': 'https://docs.example.org/step2', 'title': 'Step 2', 'text': 'Next'},
                elements=[_el('e1', 'Next', tag='button')],
                completed_steps=steps_history,
            )
        self.assertEqual(len(sent_google), 1)
        g_input = sent_google[0]['input']
        self.assertIn('Already completed in this run:', g_input)
        self.assertNotIn('alice@example.com', g_input)
        self.assertNotIn('Password', g_input)
        self.assertNotIn('token=secret', g_input)
        self.assertIn('[email]', g_input)
        self.assertIn('[redacted]', g_input)

        with patch.object(decision_engine, 'google_available', return_value=False), \
             patch.object(decision_engine, 'jev_available', return_value=True), \
             patch.object(jev_client, 'ask', side_effect=fake_jev_ask):
            decision_engine.decide_step(
                goal='click Next',
                page={'url': 'https://developer.atlassian.com/console/myapps/1', 'title': 'App', 'text': 'x'},
                elements=[_el('e1', 'Distribution', tag='a')],
                completed_steps=[{'click': 'Microfactory Studio'}],
            )
        self.assertEqual(sent_jev[0].get('already_completed_steps'), ['clicked "Microfactory Studio"'])

    def test_multistep_goal_continues_through_mid_journey_grey_arrival_when_next_pick_is_confident(self):
        pages = [
            {'url': 'https://app.test/a1', 'title': 'App', 'text': 'Overview', 'elements': [_el('e1', 'Distribution', tag='a', href='/a1/dist')]},
            {'url': 'https://app.test/a1/dist', 'title': 'Dist', 'text': 'Controls', 'elements': [_el('e2', 'Edit', tag='button')]},
            {'url': 'https://app.test/a1/dist', 'title': 'Dist', 'text': 'Editing enabled', 'elements': [_el('e3', 'Save changes', tag='button')]},
        ]
        st = {'i': 0}
        clicks = []
        seen_completed = []
        def read_fn(op, args): return dict(pages[st['i']])
        def run_fn(op, values):
            clicks.append(values['ref'])
            st['i'] = min(st['i'] + 1, len(pages) - 1)
            return {'ok': True}

        answers = [
            {'provider': 'jev-1.16.0', 'arrived': 0.05, 'pick_index': 0, 'pick_probability': 0.99},
            # Mid-journey grey-zone arrived=0.40, BUT strong next pick=0.98 -> MUST continue to click Edit!
            {'provider': 'jev-1.16.0', 'arrived': 0.40, 'pick_index': 0, 'pick_probability': 0.98},
            {'provider': 'jev-1.16.0', 'arrived': 0.95},
        ]
        class MultiEngine:
            def available(self): return True
            def decide_step(self, **kw):
                seen_completed.append(list(kw.get('completed_steps') or []))
                return answers.pop(0)

        res = goal_step.run_goal(
            run_fn, read_fn,
            {'tabId': 1, 'goal': 'Click Distribution, then click Edit', 'maxSteps': 4},
            jev=MultiEngine(), cache=action_cache.ActionCache(),
        )
        self.assertEqual(res['state'], 'arrived')
        self.assertEqual(clicks, ['e1', 'e2'])
        self.assertEqual(seen_completed[0], [])
        self.assertEqual(seen_completed[1][0]['click'], 'Distribution')

        # Near-arrival grey zone (>=0.65) must still hand over conservatively without over-clicking
        st['i'] = 1
        clicks.clear()
        class NearArrivedEngine:
            def available(self): return True
            def decide_step(self, **kw):
                return {'provider': 'jev-1.16.0', 'arrived': 0.70, 'pick_index': 0, 'pick_probability': 0.95}
        res_stop = goal_step.run_goal(
            run_fn, read_fn,
            {'tabId': 1, 'goal': 'Open Distribution', 'maxSteps': 4},
            jev=NearArrivedEngine(), cache=action_cache.ActionCache(),
        )
        self.assertEqual(res_stop['reason'], 'arrival_unclear')
        self.assertEqual(clicks, [])

    def test_not_visible_click_retries_alternate_ref_invalidates_cache_and_hands_over_if_all_hidden(self):
        pages = [
            {
                'url': 'https://marketplace.test/create', 'title': 'Create', 'text': 'Payment model',
                'elements': [
                    _el('hidden_next', 'Next', tag='button'),
                    _el('real_next', 'Next', tag='button'),
                ],
            },
            {
                'url': 'https://marketplace.test/about', 'title': 'About', 'text': 'About app',
                'elements': [_el('done', 'Tagline', tag='input')],
            },
        ]
        st = {'i': 0}
        tried = []
        def read_fn(op, args): return dict(pages[st['i']])
        def run_fn(op, values):
            tried.append(values['ref'])
            if values['ref'] == 'hidden_next':
                raise RuntimeError('NOT_VISIBLE: Element does not intersect the rendered viewport')
            st['i'] = 1
            return {'ok': True}

        class PickFirstEngine:
            def available(self): return True
            def decide_step(self, **kw):
                if kw['page']['url'].endswith('/about'):
                    return {'provider': 'gemini-decision-2', 'arrived': 0.96}
                return {'provider': 'gemini-decision-2', 'arrived': 0.05, 'pick_index': 0, 'pick_probability': 0.95}

        # Seed ActionCache with the hidden ref: NOT_VISIBLE must invalidate cache and recover via real_next!
        cache = action_cache.ActionCache()
        cache.put('https://marketplace.test/create', 'Click Next', pages[0]['elements'][0], dest_url='https://marketplace.test/about')
        res = goal_step.run_goal(
            run_fn, read_fn,
            {'tabId': 1, 'goal': 'Click Next', 'skipArrivalCheck': True},
            jev=PickFirstEngine(), cache=cache,
        )
        self.assertEqual(res['state'], 'arrived')
        self.assertEqual(tried, ['hidden_next', 'real_next'])

        # If every candidate fails NOT_VISIBLE, browser_goal returns structured handover instead of crashing
        def always_hidden(op, values):
            raise RuntimeError('NOT_VISIBLE: Element does not intersect the rendered viewport')
        st['i'] = 0
        res_handover = goal_step.run_goal(
            always_hidden, read_fn,
            {'tabId': 1, 'goal': 'Click Next', 'skipArrivalCheck': True},
            jev=PickFirstEngine(), cache=action_cache.ActionCache(),
        )
        self.assertEqual(res_handover['state'], 'needs_decision')
        self.assertEqual(res_handover['reason'], 'click_not_visible')

    def test_read_after_click_waits_through_spa_loading_skeleton_and_respects_max_wait(self):
        reads = [
            {'url': 'https://app.test/list', 'readyState': 'complete', 'text': 'Loading...', 'elements': []},
            {'url': 'https://app.test/list', 'readyState': 'complete', 'text': 'My Apps list', 'elements': [_el('a1', 'App 1'), _el('a2', 'App 2'), _el('a3', 'App 3'), _el('a4', 'App 4')]},
        ]
        def fake_dispatch(op, args):
            return reads.pop(0) if len(reads) > 1 else reads[0]
        with patch('goal_step.time.sleep', return_value=None):
            page = goal_step._read_after_click(fake_dispatch, {'tabId': 1}, before_url='https://app.test/home', expect_nav=True, max_wait=1.0)
        self.assertEqual(len(page['elements']), 4)

        # Verify max_wait bound stops polling even if skeleton never finishes loading
        clock = {'t': 0.0}
        def fake_mono(): return clock['t']
        def fake_sleep(dt): clock['t'] += dt
        skeleton_calls = {'n': 0}
        def stuck_dispatch(op, args):
            skeleton_calls['n'] += 1
            return {'url': 'https://app.test/list', 'readyState': 'complete', 'text': 'Loading...', 'elements': []}
        with patch('goal_step.time.monotonic', side_effect=fake_mono), patch('goal_step.time.sleep', side_effect=fake_sleep):
            stuck = goal_step._read_after_click(stuck_dispatch, {'tabId': 1}, before_url='https://app.test/home', expect_nav=True, max_wait=0.5)
        self.assertEqual(stuck['elements'], [])
        self.assertLessEqual(skeleton_calls['n'], 6)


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

    def test_read_tabs_skips_non_http_tabs_and_isolates_per_tab_errors(self):
        class Broker:
            def handle(self, path, data):
                op = data['op']
                if op == 'tabs':
                    return {'state': 'done', 'result': {'tabs': [
                        {'id': 1, 'url': 'about:blank'},
                        {'id': 2, 'url': 'https://ok.test/'},
                        {'id': 3, 'url': 'moz-extension://abc/options.html'},
                    ]}}
                if op == 'read' and data['args'].get('tabId') == 2:
                    return {'state': 'done', 'result': {'url': 'https://ok.test/', 'title': 'OK', 'elements': []}}
                raise AssertionError(f'Unexpected call: {data}')

        with patch.object(mcp_server, 'LOCAL_BROKER', Broker()), \
             patch.dict(os.environ, {'BROWSER_BRIDGE_TOKEN': 'tok'}):
            resp = mcp_server.handle({'method': 'tools/call', 'params': {
                'name': 'browser_macro',
                'arguments': {'device': 'dev', 'macro': 'read_tabs', 'args': {}},
            }})
        self.assertFalse(resp.get('isError'))
        body = resp['content'][0]['text']
        self.assertIn('https://ok.test/', body)
        self.assertIn('skippedTabs', body)

    def test_navigate_and_read_waits_for_spa_hydration(self):
        reads = [
            {'url': 'https://spa.test/app', 'title': 'App', 'readyState': 'complete', 'text': 'Loading...', 'elements': []},
            {'url': 'https://spa.test/app', 'title': 'App', 'readyState': 'complete', 'text': 'Loaded real content with full vendor listing and apps', 'elements': [_el('a1', 'App 1'), _el('a2', 'App 2'), _el('a3', 'App 3'), _el('a4', 'App 4')]},
        ]
        class Broker:
            def handle(self, path, data):
                if data['op'] == 'navigate':
                    return {'state': 'done', 'result': {'url': 'https://spa.test/app', 'readyState': 'complete', 'pageSettle': {'stable': True}}}
                if data['op'] == 'read':
                    return {'state': 'done', 'result': reads.pop(0) if len(reads) > 1 else reads[0]}
                return {'state': 'done', 'result': {'ok': True}}

        with patch.object(mcp_server, 'LOCAL_BROKER', Broker()), \
             patch.dict(os.environ, {'BROWSER_BRIDGE_TOKEN': 'tok'}), \
             patch('mcp_macros.time.sleep', return_value=None):
            resp = mcp_server.handle({'method': 'tools/call', 'params': {
                'name': 'browser_macro',
                'arguments': {'device': 'dev', 'macro': 'navigate_and_read', 'args': {'tabId': 1, 'url': 'https://spa.test/app'}},
            }})
        self.assertFalse(resp.get('isError'))
        self.assertIn('App 4', resp['content'][0]['text'])

    def test_batch_auto_recovers_not_visible_click_without_replaying_prior_steps(self):
        calls = []
        def fake_run(url, token, device, op, values, **kw):
            calls.append((op, values))
            if op == 'batch':
                steps = values['steps']
                if len(steps) == 2:
                    # Step 0 (fill) succeeded; step 1 (click) rejected as NOT_VISIBLE before clicking!
                    return {
                        'results': [{'op': 'fill', 'result': {'ok': True}}],
                        'completed': 1,
                        'error': {'index': 1, 'code': 'NOT_VISIBLE', 'message': 'NOT_VISIBLE: Element does not intersect the rendered viewport'},
                    }
                # Resumed batch MUST only contain step 1 (click), NEVER replay step 0 (fill)!
                self.assertEqual([s['op'] for s in steps], ['click'])
                return {'results': [{'op': 'click', 'result': {'ok': True}}], 'completed': 1}
            if op == 'scroll':
                self.assertEqual(values.get('ref'), 'b1')
                self.assertEqual(values.get('mode'), 'intoView')
                return {'ok': True}
            raise AssertionError(op)

        with patch('mcp_server.run_command', side_effect=fake_run):
            res = mcp_server.execute_browser_command(
                'http://127.0.0.1:8766', 'tok', 'dev', 'batch',
                {'tabId': 1, 'steps': [{'op': 'fill', 'args': {'ref': 'i1', 'value': 'hi'}}, {'op': 'click', 'args': {'ref': 'b1', 'autoScroll': True}}]},
            )
        self.assertNotIn('error', res)
        self.assertEqual(res['completed'], 2)
        self.assertEqual([op for op, _ in calls], ['batch', 'scroll', 'batch'])
        self.assertEqual(res['results'][1]['result']['autoRecovery']['recovery'], 'scrolled_into_view')

    def test_inspect_stale_ref_recovers_and_unstable_nav_pageSettle_runs_settle(self):
        action_cache.REF_INDEX.remember('dev', 4, {'url': 'https://app.test/x', 'documentId': 'd4', 'elements': [_el('r_old', 'Upload logo', role='button')]})
        seen_ops = []

        def fake_run(url, token, device, op, values, **kw):
            seen_ops.append(op)
            if op == 'inspect' and values.get('ref') == 'r_old':
                raise RuntimeError('STALE_REFERENCE: changed')
            if op == 'locate':
                return {'url': 'https://app.test/x', 'documentId': 'd4', 'elements': [_el('r_new', 'Upload logo', role='button')]}
            if op == 'inspect' and values.get('ref') == 'r_new':
                return {'ref': 'r_new', 'tag': 'button', 'visible': True}
            if op == 'navigate':
                return {'id': 4, 'pageSettle': {'stable': False, 'waitedMs': 35, 'navigating': True}}
            if op == 'read':
                return {'readyState': 'complete', 'url': 'https://app.test/y', 'elements': [_el('e1', 'Loaded')]}
            raise AssertionError((op, values))

        with patch('mcp_server.run_command', side_effect=fake_run), patch('page_wait.time.sleep', return_value=None):
            res_insp = mcp_server.execute_browser_command('http://127.0.0.1:8766', 'tok', 'dev', 'inspect', {'tabId': 4, 'ref': 'r_old'})
            self.assertEqual(res_insp['ref'], 'r_new')
            self.assertEqual(res_insp['autoRecovery']['recovery'], 'stale_ref_relocated')

            res_nav = mcp_server.execute_browser_command('http://127.0.0.1:8766', 'tok', 'dev', 'navigate', {'tabId': 4, 'url': 'https://app.test/y'})
            self.assertTrue(res_nav['pageSettle']['stable'])
            self.assertIn('read', seen_ops)

    def test_batch_inherits_top_level_frameId_into_steps(self):
        sent = []
        def fake_run(url, token, device, op, values, **kw):
            sent.append((op, values))
            return {'results': [{'op': s['op'], 'result': {'ok': True}} for s in values['steps']], 'completed': len(values['steps'])}

        with patch('mcp_server.run_command', side_effect=fake_run):
            res = mcp_server.execute_browser_command(
                'http://127.0.0.1:8766', 'tok', 'dev', 'batch',
                {'tabId': 1, 'frameId': 173946175568, 'steps': [{'op': 'click', 'args': {'ref': 'e1'}}, {'op': 'read', 'args': {'frameId': 99}}]},
            )
        self.assertEqual(res['completed'], 2)
        op, vals = sent[0]
        self.assertEqual(op, 'batch')
        self.assertNotIn('frameId', vals)
        self.assertEqual(vals['steps'][0]['args']['frameId'], 173946175568)
        self.assertEqual(vals['steps'][1]['args']['frameId'], 99)

    def test_covered_click_auto_scrolls_to_center_in_standalone_and_batch_without_menu_fallback(self):
        # 1) Standalone click: COVERED -> scroll intoView center -> retry succeeds
        attempts = {'click': 0}
        ops = []
        def fake_standalone(url, token, device, op, values, **kw):
            ops.append(op)
            if op == 'click':
                attempts['click'] += 1
                if attempts['click'] == 1:
                    raise RuntimeError('COVERED: Element is covered by another element')
                return {'ok': True, 'effect': 'dom_changed', 'pageSettle': {'stable': True}}
            if op == 'scroll':
                self.assertEqual(values.get('block'), 'center')
                return {'ok': True}
            raise AssertionError(op)

        with patch('mcp_server.run_command', side_effect=fake_standalone):
            res = mcp_server.execute_browser_command('http://127.0.0.1:8766', 'tok', 'dev', 'click', {'tabId': 1, 'ref': 'b1'})
        self.assertEqual(ops, ['click', 'scroll', 'click'])
        self.assertEqual(res['autoRecovery']['recovery'], 'scrolled_into_view')

        # 2) Persistent COVERED must re-raise cleanly (never follow href / open nav menu!)
        ops2 = []
        def always_covered(url, token, device, op, values, **kw):
            ops2.append(op)
            if op == 'click':
                raise RuntimeError('COVERED: Element is covered by another element')
            if op == 'scroll':
                return {'ok': True}
            raise AssertionError(f'Unexpected fallback op on COVERED: {op}')

        with patch('mcp_server.run_command', side_effect=always_covered):
            with self.assertRaises(RuntimeError):
                mcp_server.execute_browser_command('http://127.0.0.1:8766', 'tok', 'dev', 'click', {'tabId': 1, 'ref': 'b1'})
        self.assertEqual(ops2, ['click', 'scroll', 'click'])

        # 3) Batch click: COVERED at index 0 -> scroll intoView center -> resume batch cleanly
        b_calls = []
        def fake_batch(url, token, device, op, values, **kw):
            b_calls.append(op)
            if op == 'batch' and len(b_calls) == 1:
                return {'results': [], 'completed': 0, 'error': {'index': 0, 'code': 'COVERED', 'message': 'COVERED: Element is covered by another element'}}
            if op == 'scroll':
                return {'ok': True}
            if op == 'batch':
                return {'results': [{'op': 'click', 'result': {'ok': True}}], 'completed': 1}
            raise AssertionError(op)

        with patch('mcp_server.run_command', side_effect=fake_batch):
            bres = mcp_server.execute_browser_command('http://127.0.0.1:8766', 'tok', 'dev', 'batch', {'tabId': 1, 'steps': [{'op': 'click', 'args': {'ref': 'b1'}}]})
        self.assertNotIn('error', bres)
        self.assertEqual(b_calls, ['batch', 'scroll', 'batch'])
        self.assertEqual(bres['results'][0]['result']['autoRecovery']['recovery'], 'scrolled_into_view')

    def test_html_name_disambiguates_radio_groups_zero_tokens_and_richtext_div_uses_focus_type(self):
        # Exact Atlassian Marketplace step 2196 DOM shape: two Yes/No radio groups + htmlName + div[role=textbox]
        raw_page = {
            'url': 'https://marketplace.atlassian.com/manage/apps/1/versions/2/transition',
            'title': 'Make App Public', 'readyState': 'complete', 'text': 'Transition form',
            'elements': [
                {'ref': 'e77', 'tag': 'textarea', 'role': 'textbox', 'type': 'textarea', 'name': 'releaseSummary', 'accessibleName': 'Release summary*', 'visible': True, 'enabled': True},
                {'ref': 'e80', 'tag': 'div', 'role': 'textbox', 'accessibleName': 'Main content area, start typing to enter text.', 'visible': True, 'enabled': True},
                {'ref': 'e82', 'tag': 'input', 'role': 'radio', 'type': 'radio', 'name': 'isSupported', 'accessibleName': 'Yes', 'visible': True, 'enabled': True},
                {'ref': 'e83', 'tag': 'input', 'role': 'radio', 'type': 'radio', 'name': 'isSupported', 'accessibleName': 'No', 'visible': True, 'enabled': True},
                {'ref': 'e84', 'tag': 'input', 'role': 'textbox', 'type': 'url', 'name': 'documentationUrl', 'accessibleName': 'Documentation*', 'visible': True, 'enabled': True},
                {'ref': 'e85', 'tag': 'input', 'role': 'radio', 'type': 'radio', 'name': 'bonTermsSupported', 'accessibleName': 'Yes', 'visible': True, 'enabled': True},
                {'ref': 'e86', 'tag': 'input', 'role': 'radio', 'type': 'radio', 'name': 'bonTermsSupported', 'accessibleName': 'No', 'visible': True, 'enabled': True},
            ],
        }
        vis = goal_step.visible_elements(raw_page)
        # 1) Exact match via htmlName maps radio groups (True -> Yes, False -> No) + camelCase fields with ZERO remote API calls!
        with patch.object(decision_engine, '_post_google_json', side_effect=AssertionError('Must not call remote API')):
            dec = decision_engine.decide_step(
                goal='Fill form',
                page=raw_page,
                elements=vis,
                check_arrival=False,
                check_blocker=False,
                fields={'documentationUrl': 'https://a.test/docs', 'isSupported': True, 'bonTermsSupported': False},
                submit=False,
            )
        self.assertEqual(dec['provider'], 'deterministic')
        self.assertEqual(vis[dec['field_picks']['documentationUrl'][0]]['ref'], 'e84')
        self.assertEqual(vis[dec['field_picks']['isSupported'][0]]['ref'], 'e82')
        self.assertEqual(vis[dec['field_picks']['bonTermsSupported'][0]]['ref'], 'e86')
        # 2) Rich-text div[role=textbox] description includes [textbox] and emits focus + type steps in batch
        div_el = vis[1]
        self.assertIn('div[textbox]', decision_engine._el_desc(div_el))
        self.assertIn('[name=isSupported]', decision_engine._el_desc(vis[2]))
        steps = goal_step._field_steps(div_el, 'Release notes body')
        self.assertEqual(steps, [{'op': 'focus', 'args': {'ref': 'e80'}}, {'op': 'type', 'args': {'ref': 'e80', 'value': 'Release notes body'}}])
        # Radio selected for False (e86 "No") must still check(checked=True) on the "No" radio button!
        self.assertEqual(goal_step._field_steps(vis[6], False), [{'op': 'check', 'args': {'ref': 'e86', 'checked': True}}])

    def test_browser_goal_recovers_from_stale_reference_click_by_rereading_same_url(self):
        pages = [
            {'url': 'https://treniamo.it/', 'title': 'Treniamo', 'text': 'Home', 'elements': [_el('old1', 'Stations', tag='a', href='/en/station')]},
            {'url': 'https://treniamo.it/', 'title': 'Treniamo', 'text': 'Home', 'elements': [_el('new1', 'Stations', tag='a', href='/en/station')]},
            {'url': 'https://treniamo.it/en/station', 'title': 'Stations', 'text': 'Station list', 'elements': [_el('s1', 'Roma Termini')]},
        ]
        st = {'read_n': 0, 'clicked': []}
        def read_fn(op, args):
            idx = min(st['read_n'], len(pages) - 1)
            st['read_n'] += 1
            return dict(pages[idx])
        def run_fn(op, values):
            st['clicked'].append(values['ref'])
            if values['ref'] == 'old1':
                raise RuntimeError('STALE_REFERENCE: Element reference is stale')
            return {'ok': True}

        class Engine:
            def available(self): return True
            def decide_step(self, **kw):
                if kw['page']['url'].endswith('/station'):
                    return {'provider': 'gemini-decision-2', 'arrived': 0.98}
                return {'provider': 'gemini-decision-2', 'arrived': 0.05, 'pick_index': 0, 'pick_probability': 0.95}

        res = goal_step.run_goal(
            run_fn, read_fn,
            {'tabId': 1, 'goal': 'open stations page'},
            jev=Engine(), cache=action_cache.ActionCache(),
        )
        self.assertEqual(res['state'], 'arrived')
        self.assertEqual(st['clicked'], ['old1', 'new1'])
        self.assertEqual(res['path'][0]['recovery'], 'stale_ref_reread')

    def test_action_cache_terminal_dest_url_skips_arrived_api_call_and_fails_closed_on_redirect(self):
        cache = action_cache.ActionCache()
        pages = {
            'start': {'url': 'https://docs.example.org/', 'title': 'Home', 'readyState': 'complete', 'text': 'Welcome home with full docs', 'elements': [_el('e1', 'Support', tag='a', href='/support')]},
            'dest': {'url': 'https://docs.example.org/support', 'title': 'Support', 'readyState': 'complete', 'text': 'Support center full content and help articles available here for all users', 'elements': [_el('s1', 'FAQ'), _el('s2', 'Email'), _el('s3', 'Docs'), _el('s4', 'Status'), _el('s5', 'Chat'), _el('s6', 'Ticket'), _el('s7', 'Home')]},
            'login': {'url': 'https://docs.example.org/login', 'title': 'Sign in', 'readyState': 'complete', 'text': 'Please sign in to access support', 'elements': [_el('l1', 'Login')]},
        }
        cur = {'k': 'start'}
        def read_fn(op, args): return dict(pages[cur['k']])
        def run_fn(op, values):
            cur['k'] = 'dest'
            return {'ok': True}

        api_calls = {'n': 0}
        class Engine:
            def available(self): return True
            def decide_step(self, **kw):
                api_calls['n'] += 1
                if kw['page']['url'].endswith('/support'):
                    return {'provider': 'gemini-decision-2', 'arrived': 0.98}
                if kw['page']['url'].endswith('/login'):
                    return {'provider': 'jev-1.16.0', 'arrived': 0.02, 'pick_index': None, 'pick_probability': 0.1}
                return {'provider': 'gemini-decision-2', 'arrived': 0.05, 'pick_index': 0, 'pick_probability': 0.99}

        # 1) Cold run: 2 API calls (pick + arrived), commits terminal hop into ActionCache
        res1 = goal_step.run_goal(run_fn, read_fn, {'tabId': 1, 'goal': 'open Support'}, jev=Engine(), cache=cache)
        self.assertEqual(res1['state'], 'arrived')
        self.assertEqual(api_calls['n'], 2)

        # 2) Repeat run landing on exact canonical dest_url: ZERO Decision API calls!
        cur['k'] = 'start'
        api_calls['n'] = 0
        res2 = goal_step.run_goal(run_fn, read_fn, {'tabId': 1, 'goal': 'open Support'}, jev=Engine(), cache=cache)
        self.assertEqual(res2['state'], 'arrived')
        self.assertEqual(res2['path'][0]['how'], 'action_cache')
        self.assertEqual(api_calls['n'], 0)

        # 3) Fail-closed: if click unexpectedly redirects to /login instead of /support, MUST invoke Decision API!
        cur['k'] = 'start'
        api_calls['n'] = 0
        def redirect_run(op, values):
            cur['k'] = 'login'
            return {'ok': True}
        res3 = goal_step.run_goal(redirect_run, read_fn, {'tabId': 1, 'goal': 'open Support'}, jev=Engine(), cache=cache)
        self.assertEqual(res3['state'], 'needs_decision')
        self.assertEqual(api_calls['n'], 1)

    def test_speed_fastest_routes_public_pages_to_jev_single_call_without_ensemble(self):
        called = []
        def fake_google(*a, **kw):
            called.append('google')
            return {'arrived': {'noul': 0.05}, 'pick': {'choice': 'e0', 'probabilities': {'e0': 0.95}}}, 'gemini-decision-2', {}
        def fake_jev(*a, **kw):
            called.append('jev')
            # Grey-zone score (0.60) would normally trigger ensemble in balanced mode, but NOT in fastest!
            return {'arrived': {'noul': 0.05}, 'pick': {'choice': 'e0', 'probabilities': {'e0': 0.60}}}, 'jev-1.16.0', {}

        with patch.object(decision_engine, 'google_available', return_value=True), \
             patch.object(decision_engine, 'jev_available', return_value=True), \
             patch.object(decision_engine, '_call_google_decisions', side_effect=fake_google), \
             patch.object(decision_engine, '_call_jev_decisions', side_effect=fake_jev):
            res = decision_engine.decide_step(
                goal='open docs',
                page={'url': 'https://docs.example.org/', 'title': 'Docs', 'text': 'Public'},
                elements=[_el('e1', 'Tutorial', tag='a', href='/tutorial')],
                speed='fastest',
            )
        self.assertEqual(called, ['jev'])
        self.assertEqual(res['provider'], 'jev-1.16.0')

    def test_fused_click_read_uses_single_batch_rtt_on_buttons_and_never_replays_click_on_nav_unload(self):
        # 1) Non-navigating button: fused 1-RTT batch [click, read] -> ZERO separate dispatch('read') after click!
        ops = []
        def batch_run(op, values):
            ops.append((op, [s['op'] for s in values['steps']] if op == 'batch' else None))
            return {
                'completed': 2,
                'results': [
                    {'op': 'click', 'result': {'ok': True}},
                    {'op': 'read', 'result': {'url': 'https://app.test/', 'title': 'App', 'readyState': 'complete', 'text': 'Dialog open', 'elements': [_el('ok', 'Confirm')]}},
                ],
            }
        batch_run._supports_batch_click_read = True
        def read_should_not_run(op, args):
            raise AssertionError('Post-click read should have been fused into batch!')

        click_res, after = goal_step._click_and_read(
            batch_run, read_should_not_run, {'tabId': 1}, _el('b1', 'Open modal', tag='button'),
            before_url='https://app.test/', expect_nav=False, device='dev',
        )
        self.assertTrue(click_res['ok'])
        self.assertEqual(after['text'], 'Dialog open')
        self.assertEqual(ops, [('batch', ['click', 'read'])])

        # 2) If step 0 (click) succeeded and step 1 (read) failed due to navigation unload: NEVER replay click!
        ops2 = []
        def unload_batch_run(op, values):
            ops2.append(op)
            return {
                'completed': 1,
                'results': [{'op': 'click', 'result': {'ok': True}}],
                'error': {'index': 1, 'code': 'PAGE_UNLOADED', 'message': 'tab navigated'},
            }
        unload_batch_run._supports_batch_click_read = True
        def fallback_read(op, args):
            ops2.append('fallback_read')
            return {'url': 'https://app.test/next', 'title': 'Next', 'readyState': 'complete', 'text': 'Arrived at next page with full content loaded cleanly', 'elements': [_el(f'x{i}', f'Item {i}') for i in range(8)]}

        click_res2, after2 = goal_step._click_and_read(
            unload_batch_run, fallback_read, {'tabId': 1}, _el('b2', 'Continue', tag='button'),
            before_url='https://app.test/', expect_nav=False,
        )
        self.assertEqual(ops2, ['batch', 'fallback_read'])
        self.assertEqual(after2['url'], 'https://app.test/next')

        # 3) Navigating <a href="..."> link stays non-fused (click then read) to avoid mid-batch unload
        ops3 = []
        def link_run(op, values):
            ops3.append(op)
            return {'ok': True}
        link_run._supports_batch_click_read = True
        _, after3 = goal_step._click_and_read(
            link_run, fallback_read, {'tabId': 1}, _el('a1', 'Next', tag='a', href='/next'),
            before_url='https://app.test/', expect_nav=True,
        )
        self.assertEqual(ops3, ['click'])
        self.assertEqual(after3['url'], 'https://app.test/next')


if __name__ == '__main__':
    unittest.main()
