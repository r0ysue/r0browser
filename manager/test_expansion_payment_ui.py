"""Exercise desktop checkout flows against local fixtures instead of payment providers."""

from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import os
from pathlib import Path
import threading
import unittest
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright


DIST = Path(os.environ.get('R0_TEST_DIST', Path(__file__).resolve().parent / 'dist')).resolve()
EXPIRES = '2099-01-10T00:00:00Z'
PAYMENT_ID = 'fixture-payment'
PLAN_PAYMENT_ID = 'fixture-plan-payment'


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


class ExpansionPaymentUITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not (DIST / 'index.html').is_file():
            raise RuntimeError('Build the manager before running the UI tests')
        cls.server = ThreadingHTTPServer(
            ('127.0.0.1', 0), partial(QuietHandler, directory=str(DIST))
        )
        cls.addClassCleanup(cls.server.server_close)
        thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        thread.start()
        cls.addClassCleanup(thread.join, timeout=5)
        cls.addClassCleanup(cls.server.shutdown)
        cls.origin = f'http://127.0.0.1:{cls.server.server_port}'
        playwright = sync_playwright().start()
        cls.addClassCleanup(playwright.stop)
        executable = os.environ.get('R0_TEST_BROWSER')
        config = {'executable_path': executable} if executable else {'channel': 'chrome'}
        cls.browser = playwright.chromium.launch(headless=True, **config)
        cls.addClassCleanup(cls.browser.close)

    def setUp(self):
        self.context = self.browser.new_context(locale='zh-CN', service_workers='block')
        self.addCleanup(self.context.close)
        self.calls = []
        self.unexpected = []
        self.errors = []
        self.manual = None
        self.online = None
        self.payment = None
        self.plan_order = None
        self.payment_step = 0
        self.channels = {'alipay': True, 'wechat': True}
        self.context.route('**/*', self.route)
        self.page = self.context.new_page()
        self.page.on('pageerror', lambda error: self.errors.append(str(error)))
        self.page.goto(self.origin)
        self.page.get_by_role('button', name='费用中心', exact=True).click()
        expect(self.page.get_by_role('heading', name='实例扩容', exact=True)).to_be_visible()

    def tearDown(self):
        self.assertEqual(self.unexpected, [])
        self.assertEqual(self.errors, [])

    def route(self, route):
        url = urlsplit(route.request.url)
        if f'{url.scheme}://{url.netloc}' != self.origin:
            self.unexpected.append(route.request.url)
            route.abort()
            return
        path = url.path
        if not path.startswith('/api/'):
            route.continue_()
            return
        method = route.request.method
        body = route.request.post_data_json if method == 'POST' else None
        self.calls.append((method, path, body))
        entitlement = {
            'active': True,
            'plan_name': '测试套餐',
            'expires_at': EXPIRES,
            'base_instances': 100,
            'extra_instances': 20 if self.payment_step == 2 else 0,
            'total_instances': 120 if self.payment_step == 2 else 100,
            'used_instances': 0,
        }
        if path == '/api/locale':
            value = {'language': 'zh-CN'}
        elif path == '/api/state':
            value = {
                'profiles': [],
                'logs': [],
                'proxies': [],
                'groups': [],
                'kernel': '154.0.8033.0',
                'kernel_available': True,
            }
        elif path == '/api/cloud/info':
            value = {
                'signed_in': True,
                'required': True,
                'user': {'email': 'fixture@example.invalid', 'entitlement': entitlement},
            }
        elif path == '/api/cloud/mode':
            value = {'mode': 'local', 'origin': self.origin}
        elif path in ('/api/client-update', '/api/client-update/check'):
            value = {'current_version': '0.1.2', 'checked': True, 'can_install': False}
        elif path == '/api/fingerprint-templates':
            value = {'items': []}
        elif path == '/api/cloud/plans':
            value = [
                {
                    'id': 'fixture-plan',
                    'name': '测试套餐',
                    'price_fen': 6500,
                    'days': 30,
                    'instance_limit': 100,
                }
            ]
        elif path == '/api/cloud/expansions':
            value = {
                'entitlement': entitlement,
                'settings': {'max_instances': 100, 'max_days': 30},
                'grants': [],
                'orders': [item for item in (self.online, self.manual) if item],
            }
        elif path == '/api/cloud/expansions/quote' and method == 'POST':
            value = {'amount_fen': 900, 'expires_at': EXPIRES}
        elif path == '/api/cloud/expansions/orders' and method == 'POST':
            value = self.expansion_order(body)
            self.manual = value
        elif path == '/api/cloud/expansions/checkout' and method == 'POST':
            self.online = {
                **self.expansion_order(body),
                'payment_id': PAYMENT_ID,
                'payment_status': 'PENDING',
                'payment_expires_at': EXPIRES,
            }
            self.payment = self.payment_order(PAYMENT_ID, body['provider'], 900, '测试扩容')
            value = self.payment
        elif path == '/api/cloud/payments/options':
            value = {'environment': 'PRODUCTION', **self.channels}
        elif path == '/api/cloud/payments/orders':
            if method == 'POST':
                self.plan_order = self.payment_order(
                    PLAN_PAYMENT_ID, body['provider'], 6500, '测试套餐'
                )
                value = self.plan_order
            else:
                value = [self.plan_order] if self.plan_order else []
        elif path in (
            f'/api/cloud/payments/orders/{PAYMENT_ID}/checkout',
            f'/api/cloud/payments/orders/{PAYMENT_ID}/open',
        ):
            value = self.payment
        elif path == f'/api/cloud/payments/orders/{PAYMENT_ID}/check':
            self.payment_step += 1
            self.payment['status'] = self.online['payment_status'] = 'PAID'
            if self.payment_step == 2:
                self.payment['fulfilled_at'] = EXPIRES
                self.online['status'] = 'ACTIVE'
            value = self.payment
        else:
            self.unexpected.append((method, path))
            route.fulfill(status=404, json={'error': 'Unexpected test request'})
            return
        route.fulfill(json=value)

    def expansion_order(self, body):
        return {
            'id': body['id'],
            'quantity': body['quantity'],
            'days': body['days'],
            'amount_fen': body['expected_amount_fen'],
            'status': 'PENDING',
            'created_at': EXPIRES,
        }

    def payment_order(self, payment_id, provider, amount, subject):
        value = {
            'id': payment_id,
            'order_no': payment_id,
            'provider': provider,
            'status': 'PENDING',
            'amount_fen': amount,
            'subject': subject,
            'environment': 'PRODUCTION',
            'created_at': EXPIRES,
            'expires_at': EXPIRES,
        }
        if provider == 'WECHAT':
            value['code_url'] = 'weixin://fixture'
        else:
            value['payment_url'] = 'https://fixture.example.invalid'
        return value

    def quote(self):
        self.page.get_by_role('button', name='计算费用', exact=True).click()
        expect(self.page.get_by_text('本次费用 ¥9.00', exact=True)).to_be_visible()

    def checkout(self):
        self.quote()
        self.page.get_by_role('button', name='选择支付方式', exact=True).click()
        return self.page.get_by_role('dialog', name='扩容支付', exact=True)

    def history(self):
        row = self.page.locator('[aria-labelledby=expansion-orders-title]')
        row.locator('summary').click()
        return row

    def test_wechat_expansion_can_resume_and_wait_for_activation(self):
        dialog = self.checkout()
        dialog.get_by_role('radio', name='微信支付', exact=True).check()
        dialog.get_by_role('button', name='确认订单', exact=True).click()
        expect(dialog.locator('svg').filter(has_text='微信支付二维码')).to_be_visible()
        quote = next(body for _, path, body in self.calls if path.endswith('/expansions/quote'))
        checkout = next(
            body for _, path, body in self.calls if path.endswith('/expansions/checkout')
        )
        self.assertEqual(checkout, {**quote, 'expected_amount_fen': 900, 'provider': 'WECHAT'})
        dialog.get_by_role('button', name='稍后处理', exact=True).click()
        history = self.history()
        history.get_by_role('button', name='继续支付 / 查单', exact=True).click()
        expect(dialog.locator('svg').filter(has_text='微信支付二维码')).to_be_visible()
        dialog.get_by_role('button', name='我已支付，刷新结果', exact=True).click()
        expect(dialog).to_contain_text('款项已到账，系统会在套餐满足扩容条件后自动开通。')
        expect(dialog.get_by_role('button', name='完成', exact=True)).to_have_count(0)
        dialog.get_by_role('button', name='刷新', exact=True).click()
        expect(dialog).to_contain_text('支付成功，扩容已开通')
        dialog.get_by_role('button', name='完成', exact=True).click()
        expect(history.get_by_text('已开通', exact=True)).to_be_visible()
        expect(self.page.get_by_text('当前实例额度：120，已登记：0', exact=True)).to_be_visible()
        self.assertIsNone(self.manual)

    def test_alipay_expansion_reuses_the_cashier_bridge(self):
        dialog = self.checkout()
        dialog.get_by_role('radio', name='支付宝', exact=True).check()
        dialog.get_by_role('button', name='确认订单', exact=True).click()
        dialog.get_by_role('button', name='打开支付宝收银台', exact=True).click()
        self.assertEqual(self.payment['provider'], 'ALIPAY')
        self.assertIn(('POST', f'/api/cloud/payments/orders/{PAYMENT_ID}/open', {}), self.calls)
        expect(dialog.locator('svg').filter(has_text='微信支付二维码')).to_have_count(0)

    def test_existing_manual_and_subscription_orders_are_still_available(self):
        self.quote()
        self.page.get_by_role('button', name='提交扩容订单', exact=True).click()
        expect(
            self.page.get_by_role('status').get_by_text('订单已提交，核实收款后开通')
        ).to_be_visible()
        expect(self.history().get_by_text('待核实收款', exact=True)).to_be_visible()
        self.assertIsNone(self.payment)
        self.page.get_by_role('button', name='开通 / 续费', exact=True).click()
        dialog = self.page.get_by_role('dialog', name='套餐开通 / 续费', exact=True)
        dialog.get_by_role('radio', name='微信支付', exact=True).check()
        dialog.get_by_role('button', name='确认订单', exact=True).click()
        expect(dialog.locator('svg').filter(has_text='微信支付二维码')).to_be_visible()
        request = next(
            body
            for method, path, body in self.calls
            if method == 'POST' and path == '/api/cloud/payments/orders'
        )
        self.assertEqual(request['plan_id'], 'fixture-plan')
        self.assertEqual(request['expected_amount_fen'], 6500)
