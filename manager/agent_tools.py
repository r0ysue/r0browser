"""Browser operation schemas shared by CLI discovery and the local automation handler."""

from cloud import FINGERPRINT_GENERATION_SAMPLED, FINGERPRINT_GENERATION_STABLE


def _tool(name, description, properties=None, required=None, *, read_only=False, destructive=False):
    return {
        'name': name,
        'description': description,
        'inputSchema': {
            'type': 'object',
            'properties': properties or {},
            'required': required or [],
            'additionalProperties': False,
        },
        'annotations': {
            'readOnlyHint': read_only,
            'destructiveHint': destructive,
            'idempotentHint': read_only,
            'openWorldHint': name.startswith('browser_'),
        },
    }


_PROFILE_ID = {
    'type': 'string',
    'minLength': 1,
    'maxLength': 64,
    'description': 'Manager profile ID.',
}
_SESSION_ID = {
    'type': 'string',
    'minLength': 24,
    'maxLength': 128,
    'description': 'ID returned by browser_connect.',
}
_TAB_INDEX = {
    'type': 'integer',
    'minimum': 0,
    'description': "Optional zero-based tab index. Defaults to this session's active tab.",
}

MCP_TOOLS = [
    _tool(
        'profile_list',
        'List manager browser profiles and their status. CDP addresses and credentials are never returned.',
        read_only=True,
    ),
    _tool(
        'profile_create',
        'Create a new browser profile through the same fingerprint reservation flow as the manager UI.',
        {
            'name': {'type': 'string', 'minLength': 1, 'maxLength': 100},
            'group': {'type': 'string', 'maxLength': 4000},
            'tags': {'type': 'string', 'maxLength': 4000},
            'note': {'type': 'string', 'maxLength': 4000},
            'fingerprint': {'type': 'string', 'maxLength': 4000},
            'fingerprint_template_id': {'type': 'string', 'maxLength': 4000},
            'fingerprint_generation_mode': {
                'type': 'string',
                'enum': [FINGERPRINT_GENERATION_STABLE, FINGERPRINT_GENERATION_SAMPLED],
                'description': (
                    'Fingerprint generator. sampled-v1 is the default and asks the server '
                    'for the sampled generator. stable keeps the old generator for the '
                    'environments that were created with it.'
                ),
            },
            'platform': {'type': 'string', 'enum': ['windows', 'macos', 'linux', 'android']},
            'timezone': {'type': 'string', 'maxLength': 100},
            'language': {'type': 'string', 'maxLength': 1000},
            'language_auto': {
                'type': 'boolean',
                'description': (
                    'Whether the language follows the country of the exit address. '
                    'True is the default. False keeps the language that was given.'
                ),
            },
            'url': {'type': 'string', 'maxLength': 4000},
            'proxy_server': {'type': 'string', 'maxLength': 4000},
            'proxy_username': {'type': 'string', 'maxLength': 4000},
            'proxy_password': {
                'type': 'string',
                'maxLength': 4000,
                'description': 'Stored locally with Windows DPAPI; never returned.',
            },
            'proxy_preproxy': {
                'type': 'string',
                'maxLength': 4000,
                'description': (
                    'The hop that carries the connection to the proxy of the profile. '
                    'The exit address of the profile stays the one of its proxy.'
                ),
            },
            'proxy_preproxy_username': {'type': 'string', 'maxLength': 4000},
            'proxy_preproxy_password': {
                'type': 'string',
                'maxLength': 4000,
                'description': 'Stored locally with Windows DPAPI; never returned.',
            },
            'cdp_anti_detection': {
                'type': 'boolean',
                'description': 'Enable the cdp_fp anti-detection feature for this profile.',
            },
            'headless': {
                'type': 'boolean',
                'description': 'Run the browser of this profile without a window.',
            },
        },
        ['name'],
        destructive=True,
    ),
    _tool(
        'profile_open',
        'Open an existing profile and wait until its browser is ready.',
        {'profile_id': _PROFILE_ID},
        ['profile_id'],
        destructive=True,
    ),
    _tool(
        'profile_close',
        'Close a running profile gracefully and preserve its browser session.',
        {'profile_id': _PROFILE_ID},
        ['profile_id'],
        destructive=True,
    ),
    _tool(
        'browser_connect',
        'Create a short-lived MCP browser session for one already-running profile. The raw CDP URL remains inside the manager.',
        {'profile_id': _PROFILE_ID},
        ['profile_id'],
    ),
    _tool(
        'browser_navigate',
        'Navigate the session tab to an HTTP(S) URL or about:blank.',
        {
            'session_id': _SESSION_ID,
            'url': {'type': 'string', 'minLength': 1, 'maxLength': 4000},
            'tab_index': _TAB_INDEX,
        },
        ['session_id', 'url'],
    ),
    _tool(
        'browser_snapshot',
        'Read the current URL, title, visible text, and a compact list of interactive page elements.',
        {
            'session_id': _SESSION_ID,
            'tab_index': _TAB_INDEX,
        },
        ['session_id'],
        read_only=True,
    ),
    _tool(
        'browser_click',
        'Click an element by CSS selector or visible text.',
        {
            'session_id': _SESSION_ID,
            'selector': {'type': 'string', 'minLength': 1, 'maxLength': 2000},
            'text': {'type': 'string', 'minLength': 1, 'maxLength': 1000},
            'exact': {'type': 'boolean'},
            'tab_index': _TAB_INDEX,
        },
        ['session_id'],
    ),
    _tool(
        'browser_fill',
        'Fill a field by CSS selector or accessible label.',
        {
            'session_id': _SESSION_ID,
            'selector': {'type': 'string', 'minLength': 1, 'maxLength': 2000},
            'label': {'type': 'string', 'minLength': 1, 'maxLength': 1000},
            'value': {'type': 'string', 'maxLength': 100000},
            'tab_index': _TAB_INDEX,
        },
        ['session_id', 'value'],
    ),
    _tool(
        'browser_select',
        'Select one option in a <select> element.',
        {
            'session_id': _SESSION_ID,
            'selector': {'type': 'string', 'minLength': 1, 'maxLength': 2000},
            'value': {'type': 'string', 'maxLength': 4000},
            'tab_index': _TAB_INDEX,
        },
        ['session_id', 'selector', 'value'],
    ),
    _tool(
        'browser_press_key',
        'Press a keyboard key globally or on a selected element.',
        {
            'session_id': _SESSION_ID,
            'key': {'type': 'string', 'minLength': 1, 'maxLength': 100},
            'selector': {'type': 'string', 'minLength': 1, 'maxLength': 2000},
            'tab_index': _TAB_INDEX,
        },
        ['session_id', 'key'],
    ),
    _tool(
        'browser_extract_text',
        'Extract visible text from the current tab.',
        {
            'session_id': _SESSION_ID,
            'tab_index': _TAB_INDEX,
        },
        ['session_id'],
        read_only=True,
    ),
    _tool(
        'browser_screenshot',
        'Capture the current viewport or a full-page PNG screenshot.',
        {
            'session_id': _SESSION_ID,
            'full_page': {'type': 'boolean'},
            'tab_index': _TAB_INDEX,
        },
        ['session_id'],
        read_only=True,
    ),
    _tool(
        'browser_tabs',
        'List tabs in the connected browser profile.',
        {
            'session_id': _SESSION_ID,
        },
        ['session_id'],
        read_only=True,
    ),
]
