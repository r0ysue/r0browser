"""Machine-readable CLI capabilities and commands, built from the installed tool schemas."""

import json
import sys

from . import __version__, core, mcp_client
from .cli_setup import CliError

SCHEMA = 1
PROFILE = {
    'list': ('list', 'profiles[]'),
    'create': ('env create --name NAME', 'id, name'),
    'open': ('open PROFILE_ID', 'status, id'),
    'close': ('stop PROFILE_ID --wait', 'status, id'),
}
EXAMPLES = {
    'navigate': '--url https://example.com',
    'click': '--selector "#next"',
    'fill': '--label Search --value-stdin',
    'select': '--selector "#country" --value US',
    'press-key': '--key Enter',
}
AUTH_ERRORS = {
    'API_KEY_INVALID',
    'KEY_OR_PLAN_INACTIVE',
    'DEVICE_REVOKED',
    'ACCOUNT_MISMATCH',
    'OWNER_CONFIRMATION_REQUIRED',
    'AUTH_REQUIRED',
}
ERRORS = AUTH_ERRORS | {
    'CONNECTION_LIMIT_REACHED',
    'PROFILE_BUSY',
    'SESSION_EXPIRED',
    'TASK_PAUSED',
    'HANDOFF_REQUIRED',
    'RESULT_UNKNOWN',
    'RUNTIME_START_FAILED',
    'RUNTIME_VERSION_MISMATCH',
    'RUNTIME_OWNER_MISMATCH',
}


def tools():
    core.load_manager()
    from agent_tools import MCP_TOOLS

    return {t['name'].replace('_', '.', 1).replace('_', '-'): t for t in MCP_TOOLS}


def _flag(name):
    return '--session' if name == 'session_id' else '--' + name.replace('_', '-')


def add_commands(groups, out):
    def render(args, payload):
        return out(args, payload, [json.dumps(payload, ensure_ascii=False, indent=2, default=str)])

    agent = groups.add_parser('agent', help='Discover CLI capabilities without launching a browser')
    detail = agent.add_subparsers().add_parser('describe', help='Describe one operation')
    detail.add_argument('operation')
    agent.set_defaults(run=lambda a, s: render(a, discover(a, s)))
    auth = groups.add_parser('auth', help='Check R0_API_KEY')
    check = auth.add_subparsers(required=True).add_parser('status')
    check.set_defaults(run=lambda a, s: render(a, auth_status(s)))
    task = groups.add_parser('task', help='Resume a task after approval in AI & Automation')
    actions = task.add_subparsers(required=True)
    resume = actions.add_parser('resume')
    resume.add_argument('task_id')
    resume.set_defaults(
        run=lambda a, s: render(a, s.agent_runtime.call(s, 'resume', {'task_id': a.task_id}))
    )
    browser = groups.add_parser('browser', help='Control browser tabs through a local CLI session')
    commands = browser.add_subparsers(required=True)
    for op, tool in tools().items():
        if not op.startswith('browser.'):
            continue
        sub = commands.add_parser(op.split('.')[1], help=tool['description'].replace('MCP ', ''))
        schema = tool['inputSchema']
        for name, prop in schema['properties'].items():
            if name == 'profile_id':
                sub.add_argument('profile_id')
                continue
            if name == 'value' and op == 'browser.fill':
                source = sub.add_mutually_exclusive_group(required=True)
                source.add_argument('--value')
                source.add_argument(
                    '--value-stdin', action='store_true', help='Read the exact value from stdin'
                )
                continue
            option = (
                {'action': 'store_true'}
                if prop['type'] == 'boolean'
                else {'type': int if prop['type'] == 'integer' else str}
            )
            sub.add_argument(_flag(name), dest=name, required=name in schema['required'], **option)
        sub.set_defaults(tool=tool, run=lambda a, s: render(a, browser_call(a, s)))


def _has_profiles(server):
    with server.db() as connection:
        return bool(connection.execute('SELECT 1 FROM profiles LIMIT 1').fetchone())


def authorize(server, args):
    cloud = server.cloud
    if not getattr(cloud, 'required', False):
        return
    action = getattr(getattr(args, 'run', None), '__name__', '')
    if not getattr(server, 'API_KEY', ''):
        if (
            args.json
            and action in ('cmd_env_create', 'cmd_env_start', 'cmd_open')
            and not cloud.load().get('tokens')
        ):
            raise CliError('AUTH_REQUIRED', 'Set R0_API_KEY')
        return
    cloud.cli_key = server.API_KEY
    if args.group_name in ('agent', 'auth') or getattr(args, 'quick', False):
        return
    if action == 'cmd_env_stop' and cloud.cli_matches_local_owner():
        return
    if (
        action
        in (
            'cmd_account_login',
            'cmd_account_info',
            'cmd_init',
            'cmd_serve',
            'cmd_env_start',
            'cmd_env_create',
            'cmd_open',
            'cmd_status',
        )
        or args.group_name == 'doctor'
    ):
        cloud.cli_authorize(has_profiles=_has_profiles(server))
    elif (
        args.group_name
        in ('list', 'env', 'browser', 'task', 'open', 'start', 'stop', 'group', 'proxy', 'log')
        or action == 'cmd_mcp_call'
    ):
        cloud.cli_authorize(inspect=True, has_profiles=_has_profiles(server))


def auth_status(server):
    source = 'api_key' if server.cloud.cli_key else 'manager'
    try:
        if source == 'api_key':
            grant = server.cloud.cli_authorize(inspect=True, has_profiles=_has_profiles(server))
        elif server.cloud.load().get('tokens'):
            # Read-only discovery never rotates or writes desktop credentials.
            token = server.cloud.load()['tokens']['access_token']
            grant = server.cloud.http('me/entitlement', None, token)
            if not grant.get('active') or not grant.get('launch_enabled'):
                raise ValueError('KEY_OR_PLAN_INACTIVE')
        else:
            return {
                'source': 'none',
                'state': 'missing',
                'code': 'AUTH_REQUIRED',
                'env': 'R0_API_KEY',
            }
        return {
            'source': source,
            'state': 'ready',
            'expires_at': grant.get('expires_at'),
            'instance_limit': grant.get('instance_limit'),
        }
    except (ValueError, OSError) as exc:
        code = str(exc) if str(exc) in AUTH_ERRORS else 'AUTH_UNAVAILABLE'
        if getattr(exc, 'status', None) == 429:
            code = 'RATE_LIMITED'
        guidance = {
            'RATE_LIMITED': 'Wait a minute before checking authorization again.',
            'ACCOUNT_MISMATCH': 'Use the matching key or a separate CLEARCOTE_MANAGER_DATA directory.',
            'OWNER_CONFIRMATION_REQUIRED': 'Sign in as the owner in Manager or use a fresh data directory.',
            'DEVICE_REVOKED': 'Check the device in your account.',
            'KEY_OR_PLAN_INACTIVE': 'Check the key and plan expiry in your account.',
            'API_KEY_INVALID': 'Check R0_API_KEY in this terminal.',
        }
        return {
            'source': source,
            'state': 'unavailable' if code == 'AUTH_UNAVAILABLE' else 'denied',
            'code': code,
            'hint': guidance.get(code, 'Check connectivity and the server version.'),
        }


def describe(op):
    tool = tools().get(op)
    if not tool:
        raise CliError('UNKNOWN_OPERATION', 'Run r0browser agent --json to list operations')
    group, verb = op.split('.')
    schema = tool['inputSchema']
    if group == 'profile':
        command, output = PROFILE[verb]
        if verb == 'create':
            schema = {**schema, 'properties': {'name': schema['properties']['name']}}
    else:
        target = 'PROFILE_ID' if verb == 'connect' else '--session SESSION_ID'
        command = f'browser {verb} {target} ' + EXAMPLES.get(verb, '')
        output = 'session_id, task_id, profile_id' if verb == 'connect' else 'JSON result'
    if op in ('browser.click', 'browser.fill'):
        target = 'text' if verb == 'click' else 'label'
        schema = {**schema, 'anyOf': [{'required': ['selector']}, {'required': [target]}]}
    flags = {k: 'PROFILE_ID' if k == 'profile_id' else _flag(k) for k in schema['properties']}
    if op == 'browser.fill':
        flags['value'] = '--value or --value-stdin'
    errors = ['AUTH_REQUIRED', 'SESSION_EXPIRED', 'TASK_PAUSED', 'RESULT_UNKNOWN']
    if op == 'profile.open':
        errors.append('CONNECTION_LIMIT_REACHED')
    return {
        'schema_version': SCHEMA,
        'operation': op,
        'description': tool['description'].replace('MCP ', ''),
        'example': 'r0browser ' + command.strip() + ' --json',
        'input': schema,
        'flags': flags,
        'result': output,
        'read_only': tool['annotations']['readOnlyHint'],
        'requires_confirmation': op in ('profile.create', 'profile.close'),
        'requires': 'active session' if 'session_id' in flags else 'authorization',
        'errors': errors,
    }


def discover(args, server):
    if getattr(args, 'operation', ''):
        return describe(args.operation)
    auth = auth_status(server)
    kernel = server.kernels.current_version()
    ready = bool(kernel and server.kernels.has_version(kernel))
    ops = {}
    for op in tools():
        group, verb = op.split('.')
        ops.setdefault(group, []).append(verb)
    return {
        'schema_version': SCHEMA,
        'cli_version': __version__,
        'auth': auth,
        'runtime': {
            'state': 'available',
            'kernel': 'ready' if ready else 'missing',
            'kernel_version': kernel,
            'scope': 'local',
        },
        'setup': {'auth.status': 'r0browser auth status --json', 'init': 'r0browser init --json'},
        'operations': ops,
        'describe': 'r0browser agent describe OPERATION --json',
        'handoff': 'r0browser task resume TASK_ID --json',
        'next': ['profile.list']
        if auth['state'] == 'ready' and ready
        else ['init']
        if auth['state'] == 'ready'
        else ['auth.status'],
    }


def browser_call(args, server):
    schema = args.tool['inputSchema']
    if getattr(args, 'value_stdin', False):
        args.value = sys.stdin.read(100001)
    params = {}
    for name, prop in schema['properties'].items():
        value = getattr(args, name, None)
        if value is None:
            continue
        if isinstance(value, str) and not prop.get('minLength', 0) <= len(value) <= prop.get(
            'maxLength', 100000
        ):
            raise CliError('INVALID_ARGUMENT', _flag(name))
        if 'minimum' in prop and value < prop['minimum']:
            raise CliError('INVALID_ARGUMENT', _flag(name))
        params[name] = value
    for tool, target in [('browser_click', 'text'), ('browser_fill', 'label')]:
        if args.tool['name'] == tool and not (params.get('selector') or params.get(target)):
            raise CliError('INVALID_ARGUMENT', f'Use --selector or --{target}')
    if not server.API_KEY and not server.cloud.load().get('tokens'):
        raise CliError('AUTH_REQUIRED', 'Set R0_API_KEY')
    result = server.agent_runtime.call(server, args.tool['name'], params)
    return mcp_client.unpack(result)
