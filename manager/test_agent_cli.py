"""Key-only discovery, isolation and local task ownership."""

from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import shlex
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import agent_runtime
from cloud import CloudAccount, CloudUnreachable
from r0browser import cli, cli_agent


class DiscoveryTests(unittest.TestCase):
    def test_browser_call_preserves_leading_dashes(self):
        token = '--' + 'Z' * 30
        server = Mock(API_KEY='test-key')
        server.cloud.required = False
        server.agent_runtime.call.return_value = {'tabs': ['A']}
        with (
            patch.object(cli.core, 'prepare', return_value=server),
            patch.object(cli, 'choose'),
            redirect_stdout(io.StringIO()) as out,
        ):
            self.assertEqual(cli.main(['browser', 'tabs', '--session', token, '--json']), 0)
        server.agent_runtime.call.assert_called_once_with(server, 'browser_tabs', {'session_id': token})
        self.assertEqual(json.loads(out.getvalue()), {'tabs': ['A']})

    def test_session_tokens_are_values_even_with_leading_dashes(self):
        parser = cli.build_parser()
        for prefix in ('A', '-', '--'):
            token = prefix.ljust(32, '_')
            for option in (['--session', token], ['--session=' + token]):
                with self.subTest(option=option):
                    args = parser.parse_args(['browser', 'navigate', *option, '--url', 'about:blank'])
                    self.assertEqual(args.session_id, token)
                    self.assertEqual(args.url, 'about:blank')

    def test_missing_session_does_not_consume_options(self):
        parser = cli.build_parser()
        for rest in ([], ['--url', 'about:blank'], ['--help']):
            with self.subTest(rest=rest), self.assertRaisesRegex(cli.UsageError, '--session'):
                parser.parse_args(['browser', 'navigate', '--session', *rest])

    def test_every_advertised_command_example_parses(self):
        parser = cli.build_parser()
        operations = cli_agent.tools()
        self.assertIn('browser.connect', operations)
        self.assertIn('profile.list', operations)
        for operation in operations:
            with self.subTest(operation=operation):
                description = cli_agent.describe(operation)
                args = shlex.split(description['example'])
                args.remove('--json')
                command = parser.parse_args(['--json'] + args[1:])
                self.assertTrue(callable(command.run))
                if operation.startswith('browser.'):
                    self.assertEqual(command.tool['name'], operations[operation]['name'])

    def test_discovery_needs_neither_login_nor_download(self):
        cloud = Mock(cli_key='')
        cloud.load.return_value = {}
        server = SimpleNamespace(cloud=cloud, kernels=Mock())
        server.kernels.current_version.return_value = '1.0.0.0'
        server.kernels.has_version.return_value = False
        result = cli_agent.discover(SimpleNamespace(), server)
        self.assertEqual(result['auth']['code'], 'AUTH_REQUIRED')
        self.assertEqual(result['runtime']['kernel'], 'missing')
        self.assertIn('snapshot', result['operations']['browser'])
        cloud.http.assert_not_called()
        server.kernels.install.assert_not_called()

    def test_debug_address_requires_explicit_inspection(self):
        for explicit in (False, True):
            args = SimpleNamespace(json=True, group_name='env', cdp=explicit)
            with redirect_stdout(io.StringIO()) as output:
                cli.out(args, {'cdp': 'debug-address', 'access_token': 'private'})
            self.assertEqual('debug-address' in output.getvalue(), explicit)
            self.assertNotIn('private', output.getvalue())

    def test_describe_is_local_and_includes_input_alternatives(self):
        result = cli_agent.discover(SimpleNamespace(operation='browser.fill'), None)
        self.assertIn('--value-stdin', result['flags']['value'])
        self.assertEqual(len(result['input']['anyOf']), 2)
        with self.assertRaises(ValueError):
            cli_agent.describe('browser.unknown')


class KeyTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cloud = CloudAccount(self.root, lambda value: value, online_only=True)
        self.cloud.cli_key = 'test-private-key'
        self.cloud.http = Mock(
            return_value={
                'user_id': 'user',
                'workspace_id': 'workspace',
                'access_token': 'private-grant',
            }
        )

    def test_trial_launch_checks_live_leases_even_with_no_profiles(self):
        launch = {'allowed': True, 'entitlement': {'registration_trial': True}}
        self.cloud.authenticated = Mock(side_effect=[
            launch, {'used_instances': 0, 'active_connections': 3, 'total_instances': 3},
        ])
        with self.assertRaisesRegex(ValueError, 'CONNECTION_LIMIT_REACHED') as caught:
            self.cloud.check_launch()
        self.assertEqual(cli._error_code(caught.exception), 'CONNECTION_LIMIT_REACHED')
        self.cloud.authenticated.assert_called_with('me/entitlement')

    def test_full_launch_snapshot_needs_no_second_request(self):
        launch = {'allowed': True, 'entitlement': {'total_instances': 4, 'active_connections': 4}}
        self.cloud.authenticated = Mock(return_value=launch)
        with self.assertRaisesRegex(ValueError, 'CONNECTION_LIMIT_REACHED'):
            self.cloud.check_launch()
        self.cloud.authenticated.assert_called_once_with('client/launch-check', {})
        self.assertIn('CONNECTION_LIMIT_REACHED', cli_agent.describe('profile.open')['errors'])

    def test_optional_count_outage_does_not_override_launch_authorization(self):
        launch = {'allowed': True, 'entitlement': {'registration_trial': True}}
        self.cloud.authenticated = Mock(side_effect=[launch, CloudUnreachable('timeout')])
        self.assertEqual(self.cloud.check_launch(), launch)
        self.cloud.authenticated = Mock(side_effect=[launch, ValueError('denied')])
        with self.assertRaisesRegex(ValueError, 'denied'):
            self.cloud.check_launch()

    def test_launch_uses_total_capacity_and_only_known_counts(self):
        for entitlement in (
            {'instance_limit': 3, 'total_instances': 4, 'active_connections': 3},
            {'total_instances': 3, 'used_instances': 3, 'active_connections': 0},
            {'total_instances': 3, 'used_instances': 3},
        ):
            with self.subTest(entitlement=entitlement):
                launch = {'allowed': True, 'entitlement': entitlement}
                self.cloud.authenticated = Mock(return_value=launch)
                self.assertEqual(self.cloud.check_launch(), launch)
                self.cloud.authenticated.assert_called_once_with('client/launch-check', {})

    def test_only_nonsecret_binding_persists(self):
        self.cloud.cli_authorize(inspect=True)
        self.assertFalse((self.cloud.service_dir / 'cli-owner.json').exists())
        self.cloud.cli_authorize()
        binding = (self.cloud.service_dir / 'cli-owner.json').read_text('utf8')
        self.assertNotIn('private', binding)
        self.assertFalse(self.cloud.path.exists())
        self.assertEqual(
            self.cloud.load()['installation_id'], json.loads(binding)['installation_id']
        )
        self.cloud.authenticated('client/launch-check', {})
        self.cloud.http.assert_called_with('client/launch-check', {}, 'private-grant')
        self.assertTrue(self.cloud.cli_matches_local_owner())
        self.cloud.cli_key = 'another-key'
        self.assertFalse(self.cloud.cli_matches_local_owner())

    def test_reject_unknown_profile_ownership(self):
        with self.assertRaisesRegex(ValueError, 'OWNER_CONFIRMATION_REQUIRED'):
            self.cloud.cli_authorize(has_profiles=True)
        self.cloud.http.assert_not_called()

    def test_active_manager_cannot_change_owner(self):
        self.cloud.cli_authorize()
        self.cloud.load = Mock(
            return_value={'tokens': {'access_token': 'other'}, 'user_id': 'other'}
        )
        with self.assertRaisesRegex(ValueError, 'ACCOUNT_MISMATCH'):
            self.cloud.cli_authorize(inspect=True)
        self.assertFalse(self.cloud.cli_matches_local_owner())

    def test_key_denial_never_refreshes_or_uses_desktop_login(self):
        self.cloud.cli_authorize()
        self.cloud.http.reset_mock()
        exc = ValueError('denied')
        exc.status = 401
        self.cloud.http.side_effect = exc
        with self.assertRaisesRegex(ValueError, 'denied'):
            self.cloud.check_launch()
        self.cloud.http.assert_called_once_with('client/launch-check', {}, 'private-grant')
        self.assertEqual(self.cloud._cli_until, 0)


class TaskTests(unittest.TestCase):
    def setUp(self):
        self.server = SimpleNamespace(
            cleanup_mcp_sessions=Mock(),
            get_mcp_browser_session=Mock(),
            MCP_BROWSER_SESSION_TTL=900,
            MCP_BROWSER_SESSIONS={
                'old-secret': {
                    'task_id': 'task',
                    'profile_id': 'profile',
                    'state': 'active',
                    'last_action': 'connect',
                    'updated_at': 1,
                    'cdp': 'private',
                    'active_tab': 0,
                }
            },
        )

    def run_action(self, action):
        return agent_runtime._dispatch(self.server, action, {'task_id': 'task'})

    def test_handoff_revokes_old_session_and_needs_explicit_approval(self):
        self.run_action('takeover')
        with self.assertRaisesRegex(ValueError, 'HANDOFF_REQUIRED'):
            self.run_action('resume')
        self.run_action('handoff')
        result = self.run_action('resume')
        self.assertNotIn('old-secret', self.server.MCP_BROWSER_SESSIONS)
        self.assertIn(result['session_id'], self.server.MCP_BROWSER_SESSIONS)
        with self.assertRaisesRegex(ValueError, 'HANDOFF_REQUIRED'):
            self.run_action('resume')

    def test_task_list_is_not_a_credential(self):
        tasks = self.run_action('tasks')
        self.assertEqual(tasks[0]['task_id'], 'task')
        self.assertNotIn('old-secret', str(tasks))
        self.assertNotIn('private', str(tasks))
        self.run_action('end')
        self.assertEqual(self.run_action('tasks'), [])
