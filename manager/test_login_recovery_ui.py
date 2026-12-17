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
RETRY_NOTICE = '无法连接账号服务，正在重试…'


class LoginRecoveryUITests(harness.KernelNavigationTests):
    def setUp(self):
        self.cloud_session = SIGNED_IN
        super().setUp()
        self.page.clock.install()
        self.page.reload()
        expect(self.page.get_by_role('heading', name='浏览器环境', level=1)).to_be_visible()

    def route(self, route):
        url = urlsplit(route.request.url)
        if url.path != '/api/cloud/info' or f'{url.scheme}://{url.netloc}' != self.origin:
            return super().route(route)
        self.calls.append((route.request.method, url.path))
        if self.cloud_session is None:
            route.abort('internetdisconnected')
        else:
            route.fulfill(json=self.cloud_session)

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
                self.page.clock.fast_forward(30_000)
                expect(notice).to_have_count(0)
                expect(search).to_have_value('ongoing search')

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
