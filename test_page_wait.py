import unittest
from unittest.mock import patch
import page_wait


def element(ref, name, href='', tag='a', visible=True):
    return {'ref': ref, 'tag': tag, 'accessibleName': name, 'href': href, 'visible': visible, 'enabled': True}


class Clock:
    def __init__(self):
        self.now = 0.0
    def __call__(self):
        return self.now
    def sleep(self, seconds):
        self.now += seconds


class SettleTest(unittest.TestCase):
    def run_settle(self, counts, **kwargs):
        clock, reads = Clock(), iter(counts)
        def dispatch(op, args):
            value = next(reads, counts[-1])
            if isinstance(value, Exception):
                raise value
            return value
        return page_wait.settle(dispatch, {'tabId': 1}, clock=clock, sleep=clock.sleep, **kwargs), clock

    def page(self, n, state='complete'):
        return {'readyState': state, 'elements': [element('e%d' % i, 'x%d' % i) for i in range(n)]}

    def test_waits_until_count_is_stable_for_two_further_reads(self):
        evidence, clock = self.run_settle([self.page(3), self.page(5), self.page(9), self.page(9), self.page(9)], repeats=2)
        self.assertTrue(evidence['stable'])
        self.assertEqual(evidence['elements'], 9)
        self.assertAlmostEqual(clock.now, 4 * page_wait.SETTLE_INTERVAL)

    def test_read_time_counts_toward_the_pause_between_reads(self):
        clock, starts = Clock(), []
        def dispatch(op, args):
            starts.append(clock.now)
            clock.now += 0.05  # a read over the network
            return self.page(4)
        evidence = page_wait.settle(dispatch, {'tabId': 1}, repeats=2, clock=clock, sleep=clock.sleep)
        self.assertTrue(evidence['stable'])
        self.assertEqual(len(starts), 3)
        for earlier, later in zip(starts, starts[1:]):
            self.assertAlmostEqual(later - earlier, page_wait.SETTLE_INTERVAL)
        self.assertAlmostEqual(clock.now, 2 * page_wait.SETTLE_INTERVAL + 0.05)

    def test_slow_reads_are_not_followed_by_a_pause(self):
        clock, sleeps = Clock(), []
        def dispatch(op, args):
            clock.now += 0.5
            return self.page(4)
        def sleep(seconds):
            sleeps.append(seconds)
            clock.sleep(seconds)
        evidence = page_wait.settle(dispatch, {'tabId': 1}, repeats=2, clock=clock, sleep=sleep)
        self.assertTrue(evidence['stable'])
        self.assertEqual(sleeps, [])
        self.assertAlmostEqual(clock.now, 1.5)

    def test_gives_up_after_the_limit(self):
        counter = iter(range(1000))
        clock = Clock()
        evidence = page_wait.settle(lambda op, args: self.page(next(counter) + 1), {}, clock=clock, sleep=clock.sleep)
        self.assertFalse(evidence['stable'])
        self.assertLessEqual(clock.now, page_wait.SETTLE_LIMIT + page_wait.SETTLE_INTERVAL)

    def test_after_url_change_requires_ready_state_complete(self):
        evidence, _ = self.run_settle([self.page(4, 'loading')] * 3 + [self.page(4)] * 4, need_ready=True)
        self.assertTrue(evidence['stable'])
        evidence, _ = self.run_settle([self.page(4, 'loading')], need_ready=True)
        self.assertFalse(evidence['stable'])

    def test_read_errors_do_not_raise_and_stop_early(self):
        evidence, clock = self.run_settle([RuntimeError('gone')])
        self.assertFalse(evidence['stable'])
        self.assertTrue(evidence['readFailed'])
        self.assertLess(clock.now, 4)

    def test_one_failed_read_during_a_document_swap_is_tolerated(self):
        evidence, _ = self.run_settle([self.page(4), RuntimeError('swap'), self.page(4), self.page(4), self.page(4)])
        self.assertTrue(evidence['stable'])

    def test_hidden_elements_are_not_counted(self):
        page = {'elements': [element('a', 'A'), element('b', 'B', visible=False), {'ref': 'c', 'accessibleName': 'C'}]}
        self.assertEqual(len(page_wait.visible_elements(page)), 2)

    def test_empty_page_settles_after_two_consecutive_reads(self):
        evidence, clock = self.run_settle([self.page(0), self.page(0)])
        self.assertTrue(evidence['stable'])
        self.assertEqual(evidence['elements'], 0)
        self.assertAlmostEqual(clock.now, page_wait.SETTLE_INTERVAL)

    def test_settle_requests_minimal_response_fields(self):
        seen_args = []
        clock = Clock()
        def dispatch(op, args):
            seen_args.append((op, dict(args)))
            return self.page(3)
        evidence = page_wait.settle(dispatch, {'tabId': 5}, clock=clock, sleep=clock.sleep)
        self.assertTrue(evidence['stable'])
        self.assertTrue(all(op == 'read' and args.get('responseFields') == [] for op, args in seen_args))

    def test_settle_interval_and_repeats_override(self):
        self.assertEqual(page_wait.SETTLE_INTERVAL, 0.08)
        self.assertEqual(page_wait.SETTLE_REPEATS, 1)
        self.assertEqual(page_wait.SETTLE_LIMIT, 2.0)
        self.assertEqual(page_wait.READ_ELEMENTS, 80)
        evidence, clock = self.run_settle([self.page(4), self.page(4), self.page(4)], repeats=2)
        self.assertTrue(evidence['stable'])
        self.assertEqual(evidence['elements'], 4)
        self.assertAlmostEqual(clock.now, 2 * page_wait.SETTLE_INTERVAL)


class ClickRecoveryTest(unittest.TestCase):
    HIDDEN = RuntimeError('NOT_VISIBLE: Element does not intersect the rendered viewport')

    def setUp(self):
        self.calls = []
        self.clock = Clock()

    def make_run(self, hidden_refs):
        def run(op, values):
            self.calls.append((op, dict(values)))
            if op == 'click' and values.get('ref') in hidden_refs:
                raise self.HIDDEN
            return {'ok': True}
        return run

    def recover(self, run, pages, values):
        reads = iter(pages)
        def dispatch(op, args):
            if op == 'scroll':
                return {'scrolled': True}
            return next(reads)
        return page_wait.click_with_recovery(run, dispatch, values, clock=self.clock, sleep=self.clock.sleep)

    def test_normal_click_needs_no_recovery(self):
        result, recovery = self.recover(self.make_run(set()), [], {'tabId': 1, 'ref': 'e1'})
        self.assertEqual(result, {'ok': True})
        self.assertIsNone(recovery)
        self.assertEqual(len(self.calls), 1)

    def test_other_errors_propagate(self):
        def run(op, values):
            raise RuntimeError('COVERED: nope')
        with self.assertRaises(RuntimeError):
            self.recover(run, [], {'tabId': 1, 'ref': 'e1'})

    def test_hidden_entry_with_href_navigates_to_it(self):
        page = {'url': 'https://site.test/a/b', 'elements': [element('e1', 'Payments', '/payments', visible=False)]}
        result, recovery = self.recover(self.make_run({'e1'}), [page], {'tabId': 1, 'ref': 'e1'})
        self.assertEqual(recovery['recovery'], 'followed_href')
        self.assertEqual(self.calls[-1][0], 'navigate')
        self.assertEqual(self.calls[-1][1]['url'], 'https://site.test/payments')

    def test_hidden_entry_without_href_opens_main_menu_then_clicks_same_entry(self):
        hidden = [element('e1', 'Reports', '#', visible=False), element('m1', 'Main menu', tag='button')]
        opened = [element('e1', 'Reports', '#', visible=False), element('n9', 'Reports', '#'), element('m1', 'Main menu', tag='button')]
        stable = {'elements': opened}
        result, recovery = self.recover(self.make_run({'e1'}), [{'url': 'https://s.test/', 'elements': hidden}] + [stable] * 6, {'tabId': 1, 'ref': 'e1'})
        self.assertEqual(recovery['recovery'], 'opened_menu_and_clicked')
        self.assertEqual([c[1].get('ref') for c in self.calls if c[0] == 'click'], ['e1', 'e1', 'm1', 'n9'])

    def test_no_menu_button_reports_the_original_error(self):
        page = {'url': 'https://s.test/', 'elements': [element('e1', 'Reports', '#', visible=False)]}
        with self.assertRaises(RuntimeError) as caught:
            self.recover(self.make_run({'e1'}), [page], {'tabId': 1, 'ref': 'e1'})
        self.assertIn('NOT_VISIBLE', str(caught.exception))

    def test_javascript_href_is_never_followed(self):
        page = {'url': 'https://s.test/', 'elements': [element('e1', 'X', 'javascript:alert(1)', visible=False)]}
        with self.assertRaises(RuntimeError):
            self.recover(self.make_run({'e1'}), [page], {'tabId': 1, 'ref': 'e1'})
        self.assertNotIn('navigate', [c[0] for c in self.calls])


class ActionScrollAndAriaRecoveryTest(unittest.TestCase):
    HIDDEN = RuntimeError('NOT_VISIBLE: Element does not intersect the rendered viewport')

    def test_scroll_recovery_retries_once_on_not_visible(self):
        calls = []
        scrolled = False

        def run(op, values):
            calls.append(('run', op, dict(values)))
            if not scrolled:
                raise self.HIDDEN
            return {'ok': True}

        def dispatch(op, args):
            nonlocal scrolled
            calls.append(('dispatch', op, dict(args)))
            if op == 'scroll':
                scrolled = True
                return {'ok': True}
            raise AssertionError(f'unexpected dispatch: {op}')

        result, recovery = page_wait.action_with_scroll_recovery(
            run, dispatch, 'type', {'tabId': 2, 'selector': '#msg', 'text': 'hi'}
        )
        self.assertEqual(result, {'ok': True})
        self.assertEqual(recovery, {'recovery': 'scrolled_into_view'})
        self.assertEqual(calls[1], ('dispatch', 'scroll', {'tabId': 2, 'mode': 'intoView', 'block': 'center', 'selector': '#msg'}))

    def test_scroll_recovery_disabled_raises(self):
        def run(op, values):
            raise self.HIDDEN
        with self.assertRaises(RuntimeError):
            page_wait.action_with_scroll_recovery(run, lambda op, a: {}, 'type', {'tabId': 2, 'ref': 'e1'}, auto_scroll=False)

    def test_scroll_recovery_click_falls_back_to_href(self):
        calls = []
        def run(op, values):
            calls.append((op, dict(values)))
            if op == 'click':
                raise self.HIDDEN
            return {'navigated': True}
        def dispatch(op, args):
            if op == 'scroll':
                return {'ok': True}
            return {'url': 'https://site.test/', 'elements': [element('e1', 'Docs', '/docs', visible=False)]}
        result, recovery = page_wait.action_with_scroll_recovery(run, dispatch, 'click', {'tabId': 1, 'ref': 'e1'})
        self.assertEqual(result, {'navigated': True})
        self.assertEqual(recovery['recovery'], 'followed_href')

    def test_aria_check_recovery_clicks_when_invalid_target(self):
        dispatched = []
        def run(op, values):
            raise RuntimeError('INVALID_TARGET: not a native checkbox')
        def dispatch(op, args):
            dispatched.append((op, dict(args)))
            if op == 'inspect':
                return {'checked': False}
            return {'ok': True}
        result, recovery = page_wait.aria_check_recovery(run, dispatch, {'tabId': 3, 'ref': 'e2', 'checked': True})
        self.assertEqual(result, {'checked': True, 'ariaFallback': True})
        self.assertEqual(recovery, {'recovery': 'aria_check'})
        self.assertEqual(dispatched[-1], ('click', {'tabId': 3, 'ref': 'e2', 'waitForSettle': True}))

    def test_aria_check_recovery_noop_when_already_desired_state(self):
        dispatched = []
        def run(op, values):
            raise RuntimeError('INVALID_TARGET: not a native checkbox')
        def dispatch(op, args):
            dispatched.append((op, dict(args)))
            return {'checked': True}
        result, recovery = page_wait.aria_check_recovery(run, dispatch, {'tabId': 3, 'ref': 'e2', 'checked': True})
        self.assertEqual(result, {'checked': True, 'ariaFallback': True})
        self.assertEqual(recovery, {'recovery': 'aria_check'})
        self.assertEqual([op for op, _ in dispatched], ['inspect'])

    def test_aria_select_recovery_opens_and_clicks_option_case_insensitive(self):
        dispatched = []
        def run(op, values):
            raise RuntimeError('INVALID_TARGET: not a native select')
        def dispatch(op, args):
            dispatched.append((op, dict(args)))
            if op == 'locate' and args.get('name'):
                return {'elements': []}
            if op == 'locate':
                return {'elements': [{'ref': 'opt2', 'name': 'Editor'}]}
            return {'ok': True}
        result, recovery = page_wait.aria_select_recovery(run, dispatch, {'tabId': 4, 'ref': 'e3', 'values': ['editor']})
        self.assertEqual(result, {'values': ['editor'], 'ariaFallback': True})
        self.assertEqual(recovery, {'recovery': 'aria_select'})
        self.assertEqual(dispatched[0], ('click', {'tabId': 4, 'ref': 'e3', 'waitForSettle': True}))
        self.assertEqual(dispatched[-1], ('click', {'tabId': 4, 'ref': 'opt2', 'waitForSettle': True}))


class OpenSettleTargetTest(unittest.TestCase):
    def test_open_settles_returned_tab_id(self):
        import mcp_server
        calls = []
        clock = Clock()
        real_settle = page_wait.settle

        def fake_run_command(url, token, device, op, values, **kwargs):
            calls.append((op, dict(values)))
            if op == 'open':
                return {'id': 42, 'url': values['url'], 'active': values.get('active', True)}
            if op == 'read':
                return {'readyState': 'complete', 'elements': [element('e1', 'Example')]}
            raise AssertionError(f'unexpected op: {op}')

        def fake_settle(dispatch, values, **kwargs):
            return real_settle(dispatch, values, clock=clock, sleep=clock.sleep, **kwargs)

        with patch.object(mcp_server, 'run_command', side_effect=fake_run_command), \
             patch.object(mcp_server.page_wait, 'settle', side_effect=fake_settle):
            result = mcp_server.execute_browser_command(
                'http://127.0.0.1:0', 'tok', 'dev1', 'open', {'url': 'https://example.org', 'active': False}
            )

        self.assertEqual(result['id'], 42)
        self.assertTrue(result['pageSettle']['stable'])
        read_calls = [values for op, values in calls if op == 'read']
        self.assertTrue(read_calls)
        self.assertTrue(all(v.get('tabId') == 42 for v in read_calls))


if __name__ == '__main__':
    unittest.main()
