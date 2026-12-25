"""Mocked UI verification of update offers, progress, confirmation and errors."""

import json
from urllib.parse import urlsplit
from playwright.sync_api import expect
from manager.test_kernel_navigation import KernelNavigationTests


class ClientUpdateUITests(KernelNavigationTests):
    # Reuse the isolated static server and routing harness, not its inherited test cases.
    def setUp(self):
        self.update = {
            'current_version': '0.1.2',
            'checked': True,
            'can_install': True,
            'error': '',
            'diagnostic_log': 'fixture-update.log',
            'job': None,
            'release': {
                'id': 'update-fixture',
                'version': '0.1.3',
                'filename': 'fixture.exe',
                'size_bytes': 100 * 1024 * 1024,
                'sha256': 'a' * 64,
                'notes': 'Fixture update notes',
            },
        }
        self.install_error = ''
        self.install_requests = []
        super().setUp()

    def route(self, route):
        path = urlsplit(route.request.url).path
        if path.startswith('/api/client-update'):
            self.calls.append((route.request.method, path))
            status, value = 200, self.update
            if path.endswith('/download'):
                self.assertEqual(route.request.post_data_json, {'asset_id': 'update-fixture'})
                self.update['job'] = {
                    'id': 'fixture-update-job',
                    'asset_id': 'update-fixture',
                    'version': '0.1.3',
                    'status': 'downloading',
                    'progress': 30,
                    'downloaded': 30 * 1024 * 1024,
                    'total': 100 * 1024 * 1024,
                    'error': '',
                }
            elif path.endswith('/install'):
                self.install_requests.append(route.request.post_data_json)
                self.assertEqual(route.request.headers.get('r0-api-key'), 'fixture-token')
                if self.install_error:
                    status, value = 409, {'error': self.install_error}
                else:
                    self.update['job']['status'] = 'installing'
            route.fulfill(status=status, content_type='application/json', body=json.dumps(value))
        elif path == '/api/manager/control':
            route.fulfill(
                content_type='application/json', body=json.dumps({'token': 'fixture-token'})
            )
        else:
            super().route(route)

    def open_updates(self):
        self.page.get_by_role('button', name='发现新版本 0.1.3', exact=True).click()
        region = self.page.get_by_role('region', name='客户端更新', exact=True)
        expect(region).to_be_focused()
        return region

    def ready(self):
        self.page.get_by_role('button', name='下载更新', exact=True).click()
        expect(
            self.page.get_by_role('progressbar', name='客户端更新下载进度', exact=True)
        ).to_have_attribute('value', '30')
        self.update['job'].update(status='ready', progress=100)
        expect(self.page.get_by_role('button', name='安装更新', exact=True)).to_be_enabled()

    def test_update_requires_click_to_download_and_confirm_to_install(self):
        self.open_updates()
        self.assertNotIn(('POST', '/api/client-update/download'), self.calls)
        self.ready()
        self.page.get_by_role('button', name='安装更新', exact=True).click()
        dialog = self.page.get_by_role('dialog', name='确认安装客户端更新？')
        expect(dialog).to_be_visible()
        dialog.get_by_role('button', name='取消', exact=True).click()
        self.assertEqual(self.install_requests, [])
        self.page.get_by_role('button', name='安装更新', exact=True).click()
        dialog.get_by_role('button', name='确认更新并退出', exact=True).click()
        expect(
            self.page.get_by_text(
                '正在退出并启动安装向导；安装完成或取消后将重新打开管理器。', exact=True
            )
        ).to_be_visible()
        self.assertEqual(self.install_requests, [{'job_id': 'fixture-update-job'}])

    def test_busy_manager_keeps_verified_package_for_later(self):
        self.open_updates()
        self.ready()
        self.install_error = '请先关闭所有浏览器环境，再安装客户端更新'
        self.page.get_by_role('button', name='安装更新', exact=True).click()
        self.page.get_by_role('button', name='确认更新并退出', exact=True).click()
        expect(self.page.get_by_role('alert')).to_have_text(self.install_error)
        expect(self.page.get_by_role('button', name='安装更新', exact=True)).to_be_enabled()

    def test_failed_download_has_manual_retry(self):
        self.open_updates()
        self.page.get_by_role('button', name='下载更新', exact=True).click()
        self.update['job'].update(status='failed', error='fixture network failure')
        expect(self.page.get_by_role('button', name='重试下载更新', exact=True)).to_be_enabled()
        expect(self.page.get_by_role('alert')).to_have_text('fixture network failure')
        self.page.get_by_role('button', name='重试下载更新', exact=True).click()
        expect(
            self.page.get_by_role('progressbar', name='客户端更新下载进度', exact=True)
        ).to_be_visible()

    def test_no_offer_and_check_failure_are_distinct(self):
        self.update.update(release=None)
        self.page.reload()
        expect(self.page.get_by_role('button', name='发现新版本 0.1.3', exact=True)).to_have_count(
            0
        )
        self.page.get_by_role('button', name='设置', exact=True).click()
        expect(self.page.get_by_text('当前没有更高版本的推荐正式版。', exact=True)).to_be_visible()
        self.update.update(error='fixture offline')
        self.page.get_by_role('button', name='检查管理器更新', exact=True).click()
        expect(self.page.get_by_role('alert')).to_have_text('fixture offline')
        expect(self.page.get_by_text('当前没有更高版本的推荐正式版。', exact=True)).to_have_count(0)


# Keep only this suite's tests: inherited methods depend on the no-update fixture.
for _name in dir(KernelNavigationTests):
    if _name.startswith('test_'):
        setattr(ClientUpdateUITests, _name, None)
