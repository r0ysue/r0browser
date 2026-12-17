"""Manager-owned kernel launch helpers.

The manager starts and owns the browser kernel process itself. No automation
framework injects switches into the command line, so it carries neither
``--remote-debugging-pipe`` nor any other automation marker. The local CDP
port stays the only control channel.
"""

import json
import time
import urllib.request

CDP_STARTUP_TIMEOUT = 90

# The proxy parser of the kernel reads these schemes and nothing else. A scheme
# it does not know is not merely ignored: the whole proxy list is dropped, and
# every request then fails with net::ERR_NO_SUPPORTED_PROXIES before it leaves
# the machine, so the kernel looks as if it had no network at all.
CHROMIUM_PROXY_SCHEMES = ('http', 'https', 'socks4', 'socks', 'socks5')
# socks5h is the spelling of curl and Python for a SOCKS5 proxy that resolves
# the names itself. The kernel's socks5 already hands the name to the proxy,
# so the address is written without the h.
PROXY_SCHEME_ALIASES = {'socks5h': 'socks5'}


def kernel_proxy_switch(proxy):
    """The value of ``--proxy-server`` for an address of the manager.

    An address without a scheme is a local proxy of the manager and is handed
    over as it is. An address whose scheme the kernel cannot read is left
    alone as well, so nothing that starts today stops starting.
    """
    address = str(proxy or '').strip()
    scheme, separator, rest = address.partition('://')
    if not separator:
        return address
    lowered = scheme.lower()
    if lowered in PROXY_SCHEME_ALIASES:
        return f'{PROXY_SCHEME_ALIASES[lowered]}://{rest}'
    if lowered in CHROMIUM_PROXY_SCHEMES:
        return f'{lowered}://{rest}'
    return address


def kernel_launch_command(executable, profile_dir, arguments, proxy=''):
    """Build the kernel command line from the manager's own argument list."""
    command = [str(executable)]
    command += [str(argument) for argument in arguments]
    command += [
        f'--user-data-dir={profile_dir}',
        '--no-first-run',
        '--no-default-browser-check',
    ]
    if proxy:
        command.append(f'--proxy-server={kernel_proxy_switch(proxy)}')
    return command


def cdp_endpoint(port, timeout=1.0):
    """Return the DevTools endpoint description, or None while it is closed."""
    try:
        with urllib.request.urlopen(f'http://127.0.0.1:{port}/json/version', timeout=timeout) as response:
            return json.loads(response.read().decode('utf-8'))
    except Exception:
        return None


def wait_for_cdp_endpoint(port, process=None, timeout=CDP_STARTUP_TIMEOUT, should_stop=None):
    """Wait until the kernel exposes its DevTools endpoint.

    The wait ends early when the user asks the environment to stop, so a
    kernel that is slow to open its port does not keep the environment in the
    starting state after the user already closed it.
    """
    deadline = time.monotonic() + timeout
    last_check = 0.0
    while time.monotonic() < deadline:
        if process is not None and process.poll() is not None:
            return False
        now = time.monotonic()
        if should_stop is not None and now - last_check >= 1.0:
            last_check = now
            if should_stop():
                return False
        if cdp_endpoint(port):
            return True
        time.sleep(0.3)
    return False
