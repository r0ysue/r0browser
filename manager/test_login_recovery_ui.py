"""Exercise the built manager UI with temporary account-service failures."""

from urllib.parse import urlsplit

from playwright.sync_api import expect

from manager import test_kernel_navigation as harness


SIGNED_IN = {
    'required': True,
    'signed_in': True,
    'user': {'name': 'UI fixture', 'email': 'fixture@example.invalid'},
}
CLOUD_UNREACHABLE = {
    'required': True,
    'signed_in': True,
    'error': '无法连接云端服务，请检查网络后重试',
}
SESSION_EXPIRED = {'required': True, 'signed_in': False, 'error': '登录已失效'}
RETRY_NOTICE = '暂时无法验证登录状态，正在重试…'


class LoginRecoveryUITests(harness.KernelNavigationTests):
    def setUp(self):
        self.cloud_session = SIGNED_IN
        self.stall_session_check = False
        self.stalled_route = None
        super().setUp()
        self.page.clock.install()
        self.page.reload()
        expect(self.page.get_by_role('heading', name='浏览器环境', level=1)).to_be_visible()

    def route(self, route):
        url = urlsplit(route.request.url)
        if url.path != '/api/cloud/info' or f'{url.scheme}://{url.netloc}' != self.origin:
            return super().route(route)
        self.calls.append((route.request.method, url.path))
        if self.stall_session_check:
            self.stall_session_check = False
            self.stalled_route = route
            return  # Leave the request pending until the client aborts it.
        if self.cloud_session is None:
            route.abort('internetdisconnected')
        else:
            route.fulfill(json=self.cloud_session)

    def test_one_failed_check_retries_without_showing_a_notice(self):
        self.cloud_session = CLOUD_UNREACHABLE
        with self.page.expect_response('**/api/cloud/info') as first_check:
            self.page.clock.fast_forward(30_000)
        self.assertEqual(first_check.value.json(), CLOUD_UNREACHABLE)
        self.cloud_session = SIGNED_IN

        notice = self.page.get_by_text(RETRY_NOTICE, exact=True)
        with self.page.expect_response('**/api/cloud/info', timeout=5_000) as retry:
            expect(notice).to_have_count(0)
        self.assertEqual(retry.value.json(), SIGNED_IN)
        expect(notice).to_have_count(0)

    def test_polling_keeps_workspace_state_through_cloud_and_local_failures(self):
        search = self.page.get_by_placeholder('搜索环境名称、标签或代理…')
        search.fill('ongoing search')
        notice = self.page.get_by_text(RETRY_NOTICE, exact=True)

        for failure in (CLOUD_UNREACHABLE, None):
            with self.subTest(failure=failure):
                self.cloud_session = failure
                self.page.clock.fast_forward(30_000)
                expect(notice).to_be_visible()
                expect(search).to_have_value('ongoing search')

                self.cloud_session = SIGNED_IN
                if failure is None:
                    self.page.evaluate("window.dispatchEvent(new Event('online'))")
                else:
                    self.page.clock.fast_forward(30_000)
                expect(notice).to_have_count(0)
                expect(search).to_have_value('ongoing search')

    def test_stalled_check_times_out_without_overlapping_the_next_poll(self):
        self.calls.clear()
        self.stall_session_check = True
        try:
            with self.page.expect_request('**/api/cloud/info'):
                self.page.clock.fast_forward(30_000)
            self.page.clock.fast_forward(30_000)

            with self.page.expect_event(
                'requestfailed', lambda req: urlsplit(req.url).path == '/api/cloud/info'
            ):
                self.page.clock.fast_forward(5_000)
            with self.page.expect_response('**/api/cloud/info', timeout=5_000) as retry:
                expect(self.page.get_by_text(RETRY_NOTICE, exact=True)).to_have_count(0)
        finally:
            if self.stalled_route is not None:
                self.stalled_route.abort()
        self.assertEqual(retry.value.json(), SIGNED_IN)
        self.assertEqual(self.calls.count(('GET', '/api/cloud/info')), 2)

    def test_unverified_startup_offers_retry_before_showing_a_login_form(self):
        self.cloud_session = CLOUD_UNREACHABLE
        self.page.reload()
        heading = self.page.get_by_role('heading', name='暂时无法验证登录状态')
        expect(heading).to_be_visible()
        expect(self.page.get_by_label('邮箱地址')).to_have_count(0)

        self.cloud_session = SIGNED_IN
        self.page.get_by_role('button', name='重新检查连接', exact=True).click()
        expect(self.page.get_by_role('heading', name='浏览器环境', level=1)).to_be_visible()
        expect(heading).to_have_count(0)

    def test_confirmed_expiration_shows_login_after_temporary_failure(self):
        self.cloud_session = CLOUD_UNREACHABLE
        self.page.clock.fast_forward(30_000)
        expect(self.page.get_by_text(RETRY_NOTICE, exact=True)).to_be_visible()

        self.cloud_session = SESSION_EXPIRED
        self.page.clock.fast_forward(30_000)
        expect(self.page.get_by_label('邮箱地址')).to_be_visible()
        expect(self.page.get_by_role('alert')).to_have_text('登录已失效')
        expect(self.page.get_by_text(RETRY_NOTICE, exact=True)).to_have_count(0)


# Reuse the fixture server and routing harness without rerunning its test cases.
for _name in dir(harness.KernelNavigationTests):
    if _name.startswith('test_'):
        setattr(LoginRecoveryUITests, _name, None)
