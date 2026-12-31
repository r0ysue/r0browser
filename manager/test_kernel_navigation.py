"""Frontend-only regression tests; all API calls use fixtures, never real accounts.

Build manager/dist first, then run:
  .venv311\\Scripts\\python.exe -m unittest manager.test_kernel_navigation -v
Requires Playwright and Chrome (or R0_TEST_BROWSER pointing to a Chromium binary).
"""

from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import threading
import unittest
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

DIST = Path(os.environ.get('R0_TEST_DIST', Path(__file__).resolve().parent / 'dist')).resolve()
VERSION = '154.0.8033.0'
DOWNLOADING = f'内核 {VERSION} 缺失或版本不符，管理器已开始自动下载，请稍后再试'
KERNEL_OFFER = {'asset_id': 'fixture-release', 'version': VERSION, 'filename': 'fixture.7z'}


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


class KernelNavigationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not (DIST / 'index.html').exists():
            raise RuntimeError('Run npm run build in manager first')
        cls.server = ThreadingHTTPServer(
            ('127.0.0.1', 0), partial(QuietHandler, directory=str(DIST))
        )
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.origin = f'http://127.0.0.1:{cls.server.server_port}'
        cls.pw = sync_playwright().start()
        executable = os.environ.get('R0_TEST_BROWSER')
        options = {'executable_path': executable} if executable else {'channel': 'chrome'}
        try:
            cls.browser = cls.pw.chromium.launch(headless=True, **options)
        except BaseException:
            # A browser that cannot be launched must not leave the Playwright
            # instance behind: its dispatcher keeps an event loop running in
            # this thread, and every later asyncio.run() of the same process
            # then fails with "cannot be called from a running event loop".
            cls.pw.stop()
            cls.server.shutdown()
            cls.server.server_close()
            cls.thread.join(timeout=5)
            raise

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=5)

    def setUp(self):
        self.profiles = []
        self.create_error = ''
        self.start_error = DOWNLOADING
        self.launch_update = None
        self.launch_update_error = ''
        self.start_requests = []
        self.check_error = ''
        self.kernel_update_available = False
        self.expose_automatic_job = True
        self.selected_kernel_asset = None
        self.calls = []
        self.unexpected = []
        self.js_errors = []
        self.job = {
            'id': 'fixture-job',
            'asset_id': 'fixture-release',
            'version': VERSION,
            'filename': 'fixture.zip',
            'status': 'downloading',
            'downloaded': 25 * 1024 * 1024,
            'total': 100 * 1024 * 1024,
            'progress': 25,
            'error': '',
        }
        self.context = self.browser.new_context(
            viewport={'width': 1280, 'height': 800},
            locale='zh-CN',
            service_workers='block',
        )
        self.addCleanup(self.context.close)
        self.context.route('**/*', self.route)
        self.page = self.context.new_page()
        self.page.on('pageerror', lambda error: self.js_errors.append(str(error)))
        self.page.goto(self.origin)
        expect(self.page.get_by_role('heading', name='浏览器环境', level=1)).to_be_visible()

    def tearDown(self):
        self.context.close()
        self.assertEqual(self.js_errors, [])
        self.assertEqual(self.unexpected, [])

    def route(self, route):
        url = urlsplit(route.request.url)
        if f'{url.scheme}://{url.netloc}' != self.origin:
            self.unexpected.append(route.request.url)
            route.abort()
            return
        if not url.path.startswith('/api/'):
            route.continue_()
            return
        path = url.path
        method = route.request.method
        self.calls.append((method, path))
        status = 200
        if path == '/api/locale':
            value = {'language': 'zh-CN'}
        elif path == '/api/cloud/info':
            value = {
                'signed_in': True,
                'required': True,
                'user': {'name': 'UI fixture', 'email': 'fixture@example.invalid'},
            }
        elif path == '/api/cloud/mode':
            value = {'mode': 'local', 'origin': self.origin}
        elif path == '/api/state':
            value = {
                'profiles': self.profiles,
                'logs': [],
                'proxies': [],
                'groups': [],
                'kernel': VERSION,
                'kernel_available': self.job['status'] == 'completed',
                'data_dir': 'fixture-data',
                'manager_version': '0.1.2',
            }
        elif path in ('/api/client-update', '/api/client-update/check'):
            value = {
                'current_version': '0.1.2',
                'checked': True,
                'release': None,
                'job': None,
                'error': '',
                'can_install': True,
                'diagnostic_log': 'fixture-update.log',
            }
        elif path == '/api/fingerprint-templates':
            value = {
                'items': [
                    {
                        'id': 'fixture-template',
                        'name': 'Test template',
                        'platform': 'windows',
                        'fingerprint_config': {},
                    }
                ],
                'capabilities': {'sampled_fingerprint_generation': True},
            }
        elif path == '/api/profiles' and method == 'POST':
            if self.create_error:
                status, value = 400, {'error': self.create_error}
            else:
                value = {
                    **route.request.post_data_json,
                    'id': f'profile-{len(self.profiles) + 1}',
                    'status': 'stopped',
                    'error': '',
                    'cdp': '',
                    'created': 1,
                    'last_open': 0,
                }
                self.profiles.append(value)
        elif path.startswith('/api/profiles/') and path.endswith('/start'):
            body = route.request.post_data_json
            self.start_requests.append((path, body))
            if self.start_error:
                status, value = 400, {'error': self.start_error}
            elif self.launch_update and (
                body.get('check_kernel_update')
                or (
                    body.get('kernel_update_asset_id')
                    and body['kernel_update_asset_id'] != self.launch_update['asset_id']
                )
            ):
                value = {'kernel_update': self.launch_update}
            elif body.get('kernel_update_asset_id'):
                if self.launch_update_error:
                    status, value = 400, {'error': self.launch_update_error}
                else:
                    value = {'kernel_update_started': True}
                    if self.launch_update and self.launch_update.get('kind') == 'install':
                        value['kernel_job_id'] = self.job['id']
                    else:
                        self.kernel_update_available = True
            else:
                value = {'ok': True}
        elif path in ('/api/kernels', '/api/kernels/check'):
            if self.check_error:
                status, value = 503, {'error': self.check_error}
            else:
                installed = self.job['status'] == 'completed' or self.kernel_update_available
                value = {
                    'current_version': VERSION,
                    'root': 'fixture-kernels',
                    'diagnostic_log': 'fixture-kernel-install.log',
                    'installed': [
                        {
                            'version': VERSION,
                            'available': True,
                            'current': True,
                            'external': False,
                            'executable': 'fixture.exe',
                        }
                    ]
                    if installed
                    else [],
                    'releases': [
                        {
                            'id': 'fixture-release',
                            'version': VERSION,
                            'channel': 'stable',
                            'filename': 'fixture.7z'
                            if self.kernel_update_available
                            else 'fixture.zip',
                            'size_bytes': self.job['total'],
                            'sha256': 'a' * 64,
                            'recommended': True,
                            'installed': installed,
                            'managed': installed,
                            'current': installed,
                            'update_available': self.kernel_update_available,
                        }
                    ],
                    'available_versions': [VERSION] if installed else [],
                    'release_error': '',
                    'auto_download_job': self.job if self.expose_automatic_job else None,
                }
        elif path == '/api/kernels/download' and method == 'POST':
            self.selected_kernel_asset = route.request.post_data_json['asset_id']
            self.job.update(status='downloading', error='', progress=25, filename='fixture.7z')
            value = self.job
        elif path == '/api/kernels/jobs/fixture-job':
            value = self.job
        elif path in ('/api/cloud/plans', '/api/cloud/payments/orders'):
            value = []
        elif path == '/api/cloud/expansions':
            value = {
                'entitlement': {
                    'total_instances': 0,
                    'used_instances': 0,
                    'base_instances': 0,
                    'extra_instances': 0,
                },
                'settings': {'max_instances': 100, 'max_days': 30},
                'grants': [],
                'orders': [],
            }
        elif path == '/api/cloud/payments/options':
            value = {'alipay': False, 'wechat': False}
        else:
            self.unexpected.append(f'{method} {path}')
            status, value = 404, {'error': 'Unexpected test request'}
        route.fulfill(
            status=status,
            content_type='application/json',
            body=json.dumps(value, ensure_ascii=False),
        )

    def create(self, open_after=True, name='Download fixture'):
        self.page.get_by_role('button', name='新建环境', exact=True).first.click()
        self.page.get_by_placeholder('例如：日常工作 / 测试环境 01').fill(name)
        self.page.get_by_role(
            'button', name='创建并打开' if open_after else '保存环境', exact=True
        ).click()

    def follow_progress(self):
        self.page.get_by_role('button', name='查看下载进度', exact=True).click()
        expect(self.page.locator('.toast')).to_have_count(0)
        progress = self.page.get_by_role('region', name='内核下载进度', exact=True)
        expect(progress).to_be_in_viewport()
        expect(progress).to_be_focused()
        expect(self.page.get_by_role('progressbar')).to_have_attribute('value', '25')
        return progress

    def test_region_control_follows_backend_on_main_and_sign_in_pages(self):
        switcher = self.page.locator('select[aria-label="服务模式"]')
        expect(switcher).to_have_count(0)
        for signed_in in (True, False):
            if not signed_in:
                self.page.route('**/api/cloud/info', lambda route: route.fulfill(
                    json={'required': True, 'signed_in': False, 'mode': 'global'}
                ))
            for visible in (True, False):
                self.page.route('**/api/cloud/mode', lambda route: route.fulfill(json={
                    'mode': 'global', 'origin': 'https://api.r0browser.dev',
                    'switchable': visible, 'allow_local': False,
                }))
                with self.page.expect_response('**/api/cloud/mode'):
                    self.page.reload()
                self.page.wait_for_load_state('networkidle')
                if visible:
                    expect(switcher).to_be_visible()
                    expect(switcher).to_have_value('global')
                    expect(switcher.locator('option')).to_have_count(2)
                else:
                    expect(switcher).to_have_count(0)
                self.page.unroute('**/api/cloud/mode')

    def test_region_change_requires_confirmation_on_both_screens(self):
        current = 'global'
        changes = []

        def mode(route):
            nonlocal current
            if route.request.method == 'POST':
                current = route.request.post_data_json['mode']
                changes.append(current)
            route.fulfill(json={'mode': current, 'switchable': True, 'origin': self.origin})

        self.page.route('**/api/cloud/mode', mode)
        self.page.reload()
        switcher = self.page.get_by_role('combobox', name='服务模式')
        switcher.select_option('cn')
        warning = self.page.get_by_role('dialog', name='切换到国内线路？')
        expect(warning).to_contain_text('账号与数据互不相通')
        expect(warning).to_contain_text('订阅和 API Key 不能跨线路使用')
        expect(switcher).to_have_value('global')
        warning.get_by_role('button', name='取消').click()
        expect(warning).to_have_count(0)
        self.assertEqual(changes, [])
        switcher.select_option('cn')
        warning.get_by_role('button', name='确认切换').click()
        expect(switcher).to_have_value('cn')
        self.assertEqual(changes, ['cn'])

        self.page.route('**/api/cloud/info', lambda route: route.fulfill(
            json={'required': True, 'signed_in': False, 'mode': current}
        ))
        self.page.evaluate("localStorage.setItem('r0-manager-language', 'en')")
        self.page.reload()
        switcher = self.page.get_by_role('combobox', name='Service mode')
        switcher.select_option('global')
        warning = self.page.get_by_role('dialog', name='Switch to International?')
        expect(warning).to_contain_text('separate accounts and data')
        self.page.keyboard.press('Escape')
        expect(warning).to_have_count(0)
        expect(switcher).to_have_value('cn')
        self.assertEqual(changes, ['cn'])
        switcher.select_option('global')
        warning.get_by_role('button', name='Confirm switch').click()
        expect(switcher).to_have_value('global')
        self.assertEqual(changes, ['cn', 'global'])

    def test_region_change_error_preserves_current_mode(self):
        message = '请先关闭正在运行的浏览器环境，再切换服务模式'

        def mode(route):
            if route.request.method == 'POST':
                route.fulfill(status=400, json={'error': message})
            else:
                route.fulfill(json={'mode': 'global', 'switchable': True, 'origin': self.origin})

        self.page.route('**/api/cloud/mode', mode)
        self.page.reload()
        switcher = self.page.get_by_role('combobox', name='服务模式')
        switcher.select_option('cn')
        warning = self.page.get_by_role('dialog', name='切换到国内线路？')
        warning.get_by_role('button', name='确认切换').click()
        expect(warning.get_by_role('alert')).to_have_text(message)
        warning.get_by_role('button', name='取消').click()
        expect(warning).to_have_count(0)
        expect(switcher).to_have_value('global')

    def test_profile_list_shows_each_kernel_version_and_the_local_default(self):
        pinned = '159.0.8154.105'
        self.job.update(status='completed', progress=100)
        self.profiles = [
            {'id': 'profile-1', 'name': 'Pinned', 'status': 'running', 'kernel_version': pinned},
            {'id': 'profile-2', 'name': 'Legacy', 'status': 'stopped'},
        ]
        self.page.get_by_title('刷新列表').click()
        expect(self.page.get_by_text(f'当前默认内核 · Chromium {VERSION}', exact=True)).to_be_visible()
        expect(self.page.get_by_role('columnheader', name='浏览器内核版本')).to_be_visible()
        for name, version in [('Pinned', pinned), ('Legacy', VERSION)]:
            row = self.page.get_by_role('row').filter(has_text=name)
            expect(row.get_by_role('cell', name=version, exact=True)).to_be_visible()

    def test_kernel_picker_shows_download_status_and_saves_the_version(self):
        missing = '159.0.8154.105'
        self.context.route(
            f'{self.origin}/api/kernels',
            lambda route: route.fulfill(
                json={
                    'releases': [{'version': missing}, {'version': VERSION}],
                    'available_versions': [VERSION],
                    'release_error': '',
                }
            ),
        )
        self.page.get_by_role('button', name='新建环境', exact=True).first.click()
        self.page.get_by_placeholder('例如：日常工作 / 测试环境 01').fill('Kernel picker fixture')

        self.page.locator('.editor-tabs').get_by_role('button', name='指纹设置').click()
        picker = self.page.get_by_label('浏览器内核版本')
        expect(picker.locator('option')).to_have_text(
            [f'Chrome {missing} · 未下载', f'Chrome {VERSION} · 已下载']
        )
        expect(picker).to_have_value(missing)
        picker.select_option(VERSION)
        self.page.get_by_role('button', name='保存环境', exact=True).click()
        expect(self.page.locator('.editor')).to_have_count(0)
        self.assertEqual(self.profiles[0]['kernel_version'], VERSION)

    def test_create_and_open_keeps_one_profile_and_follows_live_progress(self):
        self.create()
        expect(self.page.locator('.editor')).to_have_count(0)
        expect(self.page.get_by_role('button', name='Download fixture', exact=True)).to_be_visible()
        # A slow reader must still be able to use the action after the usual toast timeout.
        self.page.wait_for_timeout(4800)
        progress = self.follow_progress()
        self.assertEqual(len(self.profiles), 1)
        self.assertEqual(self.calls.count(('POST', '/api/profiles')), 1)
        self.assertNotIn(('POST', '/api/kernels/download'), self.calls)
        self.job.update(progress=60, downloaded=60 * 1024 * 1024)
        expect(self.page.get_by_role('progressbar')).to_have_attribute('value', '60')
        # Polling should not steal focus back after navigation has finished.
        self.page.get_by_role('button', name='检查更新', exact=True).focus()
        self.job.update(progress=80)
        expect(self.page.get_by_role('progressbar')).to_have_attribute('value', '80')
        expect(self.page.get_by_role('button', name='检查更新', exact=True)).to_be_focused()
        self.job.update(status='completed', progress=100)
        expect(progress).to_have_count(0)
        expect(self.page.get_by_text('内核下载、校验并安装完成。', exact=True)).to_be_visible()

    def test_existing_profile_and_batch_errors_offer_the_same_action(self):
        self.create(open_after=False)
        self.page.get_by_role('button', name='打开', exact=True).click()
        self.follow_progress()
        self.page.get_by_role('button', name='浏览器环境').click()
        self.page.get_by_role('checkbox', name='选择 Download fixture', exact=True).check()
        self.page.get_by_role('button', name='批量启动', exact=True).click()
        expect(self.page.locator('.toast')).to_contain_text('0 个成功')
        self.follow_progress()

    def test_creation_failure_retains_draft_without_download_action(self):
        self.create_error = '请求失败'
        self.create()
        expect(self.page.get_by_placeholder('例如：日常工作 / 测试环境 01')).to_have_value(
            'Download fixture'
        )
        expect(self.page.get_by_role('button', name='查看下载进度')).to_have_count(0)
        self.assertEqual(len(self.profiles), 0)

    def test_creation_expired_license_opens_recharge_dialog(self):
        self.create_error = '授权已到期或被撤销'
        self.create(open_after=False)
        prompt = self.page.get_by_role('alertdialog')
        expect(
            prompt.get_by_role('heading', name='授权已到期，无法保存环境', exact=True)
        ).to_be_visible()
        expect(prompt).to_contain_text('请充值或续费后再创建新的浏览器环境')
        prompt.get_by_role('button', name='暂不充值', exact=True).click()
        expect(prompt).to_have_count(0)
        expect(self.page.get_by_placeholder('例如：日常工作 / 测试环境 01')).to_have_value(
            'Download fixture'
        )
        self.page.get_by_role('button', name='保存环境', exact=True).click()
        self.page.get_by_role('alertdialog').get_by_role(
            'button', name='去充值', exact=True
        ).click()
        expect(self.page.get_by_role('heading', name='费用中心', exact=True).first).to_be_visible()
        expect(self.page.locator('.editor')).to_have_count(0)
        self.assertEqual(len(self.profiles), 0)

    def test_failed_job_opens_retry_details_instead_of_empty_progress(self):
        self.job.update(status='failed', error='fixture TLS error', stage='download')
        self.start_error = f'内核 {VERSION} 上次安装失败：fixture TLS error。请在内核页面手动重试；诊断日志：fixture.log'
        self.create()
        self.page.get_by_role('button', name='查看下载进度').click()
        manager = self.page.get_by_role('region', name='浏览器内核管理', exact=True)
        expect(manager).to_be_focused()
        expect(manager.get_by_role('alert')).to_contain_text('fixture TLS error')
        expect(self.page.get_by_role('button', name='下载并安装', exact=True)).to_be_enabled()
        expect(self.page.get_by_role('progressbar')).to_have_count(0)

    def test_progress_request_failure_still_focuses_error_and_allows_retry(self):
        self.check_error = 'fixture service unavailable'
        self.create()
        self.page.get_by_role('button', name='查看下载进度').click()
        manager = self.page.get_by_role('region', name='浏览器内核管理', exact=True)
        expect(manager).to_be_focused()
        expect(manager.get_by_role('alert')).to_have_text(self.check_error)
        expect(self.page.get_by_role('button', name='检查更新', exact=True)).to_be_enabled()

    def test_installed_kernel_update_can_be_retried_without_losing_the_old_install(self):
        self.job.update(status='failed', error='replacement download failed')
        self.kernel_update_available = True
        self.page.get_by_role('button', name='设置', exact=True).click()
        manager = self.page.get_by_role('region', name='浏览器内核管理', exact=True)
        expect(manager.get_by_role('alert')).to_have_text('replacement download failed')
        update = manager.get_by_role('button', name='更新此版本', exact=True)
        expect(update).to_be_enabled()
        self.assertIsNone(self.selected_kernel_asset)

        update.click()
        expect(update).to_be_disabled()
        self.assertEqual(self.selected_kernel_asset, 'fixture-release')
        self.kernel_update_available = False
        self.job.update(status='completed', progress=100)
        expect(update).to_have_count(0)
        expect(manager.get_by_text('内核下载、校验并安装完成。', exact=True)).to_be_visible()

    def test_missing_kernel_consent_can_be_cancelled_without_opening(self):
        self.start_error = ''
        self.launch_update = {**KERNEL_OFFER, 'kind': 'install'}
        self.create()
        prompt = self.page.get_by_role('dialog', name='需要下载内核')
        expect(prompt).to_be_visible()
        expect(prompt).to_contain_text(f'Chrome {VERSION}')
        expect(prompt.get_by_role('button', name='继续使用', exact=True)).to_have_count(0)
        prompt.get_by_role('button', name='取消', exact=True).click()
        expect(prompt).to_have_count(0)
        self.assertEqual(
            self.start_requests,
            [('/api/profiles/profile-1/start', {'check_kernel_update': True})],
        )

    def test_missing_kernel_install_tracks_the_explicit_job_and_shows_failure(self):
        self.start_error = ''
        self.launch_update = {**KERNEL_OFFER, 'kind': 'install'}
        self.expose_automatic_job = False
        self.create(open_after=False)
        self.page.get_by_role('button', name='打开', exact=True).click()
        prompt = self.page.get_by_role('dialog', name='需要下载内核')
        prompt.get_by_role('button', name='下载并安装', exact=True).click()
        progress = self.page.get_by_role('region', name='内核下载进度', exact=True)
        expect(progress).to_be_in_viewport()
        expect(progress).to_contain_text('25%')
        self.job.update(
            status='failed',
            stage='installing',
            error='Windows 拒绝访问目标目录',
            diagnostic_log='fixture-download.log',
        )
        failure = self.page.get_by_role('region', name=f'Chrome {VERSION} 安装失败')
        expect(failure.get_by_role('alert')).to_have_text('Windows 拒绝访问目标目录')
        expect(failure).to_contain_text('fixture-download.log')
        expect(failure).to_contain_text('正在安装内核')
        self.assertEqual(
            self.start_requests,
            [
                ('/api/profiles/profile-1/start', {'check_kernel_update': True}),
                ('/api/profiles/profile-1/start', {'kernel_update_asset_id': KERNEL_OFFER['asset_id']}),
            ],
        )

    def test_create_and_open_can_keep_using_the_installed_kernel(self):
        self.start_error = ''
        self.launch_update = KERNEL_OFFER
        self.create()

        path = '/api/profiles/profile-1/start'
        prompt = self.page.get_by_role('dialog', name='内核有可用更新')
        expect(prompt).to_be_visible()
        expect(prompt).to_contain_text(VERSION)
        keep = prompt.get_by_role('button', name='继续使用', exact=True)
        expect(keep).to_be_focused()
        self.assertEqual(self.start_requests, [(path, {'check_kernel_update': True})])

        keep.click()
        expect(prompt).to_have_count(0)
        expect(self.page.locator('.toast')).to_contain_text('正在启动浏览器')
        self.assertEqual(self.start_requests[-1], (path, {}))
        self.assertEqual(self.calls.count(('POST', '/api/profiles')), 1)
        self.assertNotIn(('POST', '/api/kernels/download'), self.calls)

    def test_saving_does_not_prompt_and_opening_can_install_the_update(self):
        self.start_error = ''
        self.launch_update = KERNEL_OFFER
        self.create(open_after=False)
        expect(self.page.locator('.editor')).to_have_count(0)
        prompt = self.page.get_by_role('dialog', name='内核有可用更新')
        expect(prompt).to_have_count(0)
        self.assertEqual(self.start_requests, [])

        self.page.get_by_role('button', name='打开', exact=True).click()
        expect(prompt).to_be_visible()
        prompt.get_by_role('button', name='更新内核', exact=True).click()
        expect(prompt).to_have_count(0)
        expect(self.page.get_by_role('region', name='内核下载进度')).to_be_in_viewport()
        path = '/api/profiles/profile-1/start'
        self.assertEqual(
            self.start_requests,
            [
                (path, {'check_kernel_update': True}),
                (path, {'kernel_update_asset_id': KERNEL_OFFER['asset_id']}),
            ],
        )

    def test_changed_package_requires_another_choice_and_can_be_dismissed(self):
        self.start_error = ''
        self.launch_update = KERNEL_OFFER
        self.create()
        prompt = self.page.get_by_role('dialog', name='内核有可用更新')
        expect(prompt).to_contain_text('fixture.7z')
        self.launch_update = {**KERNEL_OFFER, 'asset_id': 'new-offer', 'filename': 'new.7z'}
        prompt.get_by_role('button', name='更新内核', exact=True).click()
        expect(prompt).to_contain_text('new.7z')
        self.page.keyboard.press('Escape')
        expect(prompt).to_have_count(0)
        self.assertEqual(len(self.start_requests), 2)
        self.assertEqual(self.start_requests[-1][1], {'kernel_update_asset_id': 'fixture-release'})

    def test_update_request_failure_leaves_continue_choice_available(self):
        self.start_error = ''
        self.launch_update = KERNEL_OFFER
        self.launch_update_error = '内核正在使用，请先关闭使用该版本的环境后再更新'
        self.create()
        prompt = self.page.get_by_role('dialog', name='内核有可用更新')
        prompt.get_by_role('button', name='更新内核', exact=True).click()
        expect(prompt.get_by_role('alert')).to_contain_text('内核正在使用')
        prompt.get_by_role('button', name='继续使用', exact=True).click()
        expect(prompt).to_have_count(0)
        self.assertEqual(self.start_requests[-1][1], {})

    def test_batch_start_asks_once_for_profiles_using_the_same_package(self):
        self.start_error = ''
        self.launch_update = KERNEL_OFFER
        for name in ('First fixture', 'Second fixture'):
            self.create(open_after=False, name=name)
            expect(self.page.locator('.editor')).to_have_count(0)
            self.page.get_by_role('checkbox', name=f'选择 {name}', exact=True).check()
        self.page.get_by_role('button', name='批量启动', exact=True).click()
        prompt = self.page.get_by_role('dialog', name='内核有可用更新')
        expect(prompt).to_contain_text('此选择将用于 2 个环境。')
        prompt.get_by_role('button', name='继续使用', exact=True).click()
        expect(prompt).to_have_count(0)
        self.assertEqual(
            [body for _, body in self.start_requests],
            [{'check_kernel_update': True}, {'check_kernel_update': True}, {}, {}],
        )

    def test_billing_action_is_preserved(self):
        self.start_error = '当前套餐不可用，请先充值或续费'
        self.create()
        expect(self.page.get_by_role('button', name='查看下载进度')).to_have_count(0)
        self.page.get_by_role('button', name='去充值', exact=True).click()
        expect(self.page.get_by_role('heading', name='费用中心', exact=True).first).to_be_visible()

    def test_english_action_and_successful_start(self):
        self.create()
        self.page.get_by_role('combobox', name='界面语言').select_option('en')
        self.page.get_by_role('button', name='View download progress', exact=True).click()
        expect(
            self.page.get_by_role('region', name='Engine download progress', exact=True)
        ).to_be_in_viewport()
        self.page.get_by_role('combobox', name='Interface language').select_option('zh-CN')
        self.page.get_by_role('button', name='浏览器环境').click()
        self.start_error = ''
        self.page.get_by_role('button', name='打开', exact=True).click()
        expect(self.page.locator('.toast')).to_contain_text('正在启动浏览器')
        expect(self.page.get_by_role('button', name='查看下载进度')).to_have_count(0)

    def test_cdp_anti_detection_is_an_optional_launch_setting(self):
        self.page.get_by_role('button', name='新建环境', exact=True).first.click()
        self.page.get_by_placeholder('例如：日常工作 / 测试环境 01').fill('CDP option fixture')
        self.page.locator('.editor-tabs button').nth(3).click()
        option = self.page.locator(
            'label.launch-option', has=self.page.get_by_text('cdp_fp', exact=True)
        ).get_by_role('checkbox')
        expect(option).to_be_checked()
        option.uncheck()
        self.page.locator('.editor-footer .primary').click()
        expect(self.page.locator('.editor')).to_have_count(0)
        self.assertEqual(len(self.profiles), 1)
        self.assertIs(self.profiles[0]['cdp_anti_detection'], False)

    def test_new_profile_defaults_to_browserscan(self):
        self.page.get_by_role('button', name='新建环境', exact=True).first.click()
        self.page.locator('.editor-tabs button').nth(3).click()
        expect(self.page.get_by_role('textbox', name='启动网址', exact=True)).to_have_value(
            'https://www.browserscan.net/'
        )

    def test_timezone_list_is_complete_and_shanghai_remains_default(self):
        self.page.get_by_role('button', name='新建环境', exact=True).first.click()
        self.page.locator('.editor-tabs button').nth(2).click()
        timezone = self.page.get_by_role('combobox', name='时区', exact=True)
        expect(timezone).to_have_value('Asia/Shanghai')
        options = timezone.locator('option')
        self.assertGreater(options.count(), 300)
        expect(options.first).to_have_attribute('value', 'Asia/Shanghai')
        timezone.select_option('Pacific/Auckland')
        expect(timezone).to_have_value('Pacific/Auckland')


if __name__ == '__main__':
    unittest.main()
