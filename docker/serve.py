# -*- coding: utf-8 -*-
"""Start one fingerprinted R0Browser kernel and keep it running.

This is what the image does when it is started without a command. The kernel
opens its DevTools port on the loopback interface - it is a fingerprint
browser and never hands DevTools to the network, whatever address it is asked
to listen on - so this also runs a small forwarder that publishes that port on
``0.0.0.0`` under ``R0BROWSER_PUBLISH_PORT``. Publishing it hands the browser
to everyone who can reach that port, so only publish it where that is wanted.

A key-only launch uses the local Linux template. Supply R0_EMAIL and
R0_PASSWORD for cloud sampling, or mount a R0BROWSER_FINGERPRINT_CONFIG file.
"""

import os
import select
import signal
import socket
import socketserver
import sys
import threading

from browser_runtime import browser_options, close_browser

ENV_KERNEL_PORT = 'R0BROWSER_CDP_PORT'
ENV_PUBLISH_PORT = 'R0BROWSER_PUBLISH_PORT'


class _Forwarder(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, address, target):
        self.target = target
        super().__init__(address, _ForwardHandler)

    def handle_error(self, request, client_address):
        pass


class _ForwardHandler(socketserver.BaseRequestHandler):
    def handle(self):
        target = self.server.target
        try:
            upstream = socket.create_connection(target, timeout=10)
        except OSError:
            return
        sockets = (self.request, upstream)
        try:
            while True:
                readable, _, _ = select.select(sockets, [], [], 120)
                if not readable:
                    break
                for source in readable:
                    data = source.recv(65536)
                    if not data:
                        return
                    (upstream if source is self.request else self.request).sendall(data)
        except OSError:
            pass
        finally:
            for item in sockets:
                try:
                    item.close()
                except OSError:
                    pass


def main():
    from r0browser import cloud_login, launch

    email = os.environ.get('R0_EMAIL', '').strip()
    password = os.environ.get('R0_PASSWORD', '')
    account = None
    if email and password:
        account = cloud_login(email, password)
        print('signed in', flush=True)

    kernel_port = int(os.environ.get(ENV_KERNEL_PORT, '').strip() or 9333)
    publish_port = int(os.environ.get(ENV_PUBLISH_PORT, '').strip() or 9222)
    options = browser_options(
        api_key=os.environ.get('R0_API_KEY', '').strip(),
        account=account,
        fingerprint=os.environ.get('R0BROWSER_FINGERPRINT_CONFIG', '').strip(),
    )
    browser = launch(cdp_port=kernel_port, **options)

    forwarder = _Forwarder(('0.0.0.0', publish_port), ('127.0.0.1', kernel_port))
    threading.Thread(target=forwarder.serve_forever, daemon=True).start()

    print('', flush=True)
    print('r0browser is up', flush=True)
    print('  kernel      : %s' % browser.kernel_version, flush=True)
    print('  fingerprint : %s' % browser.fingerprint_source, flush=True)
    print(
        '  verified    : %s after %s tab(s)'
        % (browser.fingerprint_verified, browser.fingerprint_attempts),
        flush=True,
    )
    print('  api key     : %s' % browser.api_key_source, flush=True)
    print('  devtools    : %s (loopback only)' % browser.cdp_url, flush=True)
    print('  published   : http://0.0.0.0:%d' % publish_port, flush=True)
    print('', flush=True)
    print('R0BROWSER_CDP_URL=http://127.0.0.1:%d' % publish_port, flush=True)

    stop = threading.Event()

    def handle(signum, frame):  # noqa: ARG001 - the handler only has to wake the wait
        print('received signal %s, shutting down' % signum, flush=True)
        stop.set()

    signal.signal(signal.SIGTERM, handle)
    signal.signal(signal.SIGINT, handle)
    try:
        while not stop.wait(1.0):
            if browser.process is not None and browser.process.poll() is not None:
                print('Kernel exited while serving CDP.', file=sys.stderr, flush=True)
                return 1
    finally:
        forwarder.shutdown()
        forwarder.server_close()
        close_browser(browser)
    return 0


if __name__ == '__main__':
    sys.exit(main())
