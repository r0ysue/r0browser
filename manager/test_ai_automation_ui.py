"""Isolated desktop UI checks. Build manager/dist before running."""

from urllib.parse import urlsplit

from playwright.sync_api import expect

from manager import test_kernel_navigation as fixtures


class AIAutomationTests(fixtures.KernelNavigationTests):
    def setUp(self):
        self.tasks = []
        self.revision = None
        self.documents = 0
        self.status = 200
        self.signed_in = True
        self.cli_installed = True
        super().setUp()

    def route(self, route):
        url = urlsplit(route.request.url)
        if f'{url.scheme}://{url.netloc}' != self.origin:
            return super().route(route)
        if url.path == '/' and self.revision:
            self.documents += 1
            data = (fixtures.DIST / 'index.html').read_text(encoding='utf8')
            marker = f'<meta name="r0-ui-build" content="{self.revision}">'
            return route.fulfill(
                content_type='text/html', body=data.replace('<head>', '<head>' + marker)
            )
        if url.path == '/api/ui-version':
            return route.fulfill(status=self.status, json={'revision': self.revision})
        if url.path == '/api/cloud/info':
            return route.fulfill(
                json={
                    'signed_in': self.signed_in,
                    'required': True,
                    'user': {'id': 'demo', 'name': '演示账号', 'email': 'demo@example.invalid'}
                    if self.signed_in
                    else None,
                }
            )
        if url.path == '/api/cloud/api-key':
            return route.fulfill(
                json={
                    'user_id': 'demo',
                    'entitlement': {
                        'active': True,
                        'launch_enabled': True,
                        'revoked': False,
                        'plan_name': '个人版',
                        'expires_at': '2030-12-31T12:00:00Z',
                    },
                    'item': {
                        'id': 'test',
                        'key_prefix': 'r0_demo',
                        'key_last4': '1234',
                        'can_reveal': True,
                        'status': 'ACTIVE',
                    },
                }
            )
        if url.path == '/api/cloud/api-key/reveal':
            return route.fulfill(json={'id': 'test', 'api_key': 'test-key-never-copy-into-prompts'})
        if url.path == '/api/agent/status':
            return route.fulfill(
                json={
                    'cli_installed': self.cli_installed,
                    'cli_version': '0.3.2',
                    'compatible': self.cli_installed,
                    'auth': 'manager',
                    'kernel_version': fixtures.VERSION,
                }
            )
        if url.path == '/api/agent/tasks':
            if route.request.method == 'POST':
                self.assertEqual(
                    route.request.post_data_json, {'task_id': 'test', 'action': 'pause'}
                )
                self.tasks[0]['state'] = 'paused'
                return route.fulfill(json={'ok': True})
            return route.fulfill(json={'tasks': self.tasks})
        return super().route(route)

    def open_agent(self):
        self.page.get_by_role('button', name='AI & 自动化', exact=True).click()
        expect(self.page.locator('.topbar strong').first).to_have_text('AI & 自动化')
        expect(self.page.locator('h1')).to_have_text('AI & 自动化.')
        expect(self.page.locator('.account-key-agent code')).to_contain_text('r0_demo')
        expect(self.page.get_by_role('heading', name='快速开始')).to_be_visible()

    def test_settings_opens_automation(self):
        self.page.get_by_role('button', name='设置', exact=True).click()
        self.page.get_by_role('button', name='打开 AI & 自动化', exact=True).click()
        expect(self.page.locator('h1')).to_have_text('AI & 自动化.')
        expect(self.page.locator('.ai-automation .agent-start')).to_be_visible()

    def test_quick_start(self):
        self.open_agent()
        self.page.evaluate("""Object.defineProperty(navigator, 'clipboard', {value: {
            writeText: async text => { window.copiedText = text; }
        }})""")
        self.page.get_by_role('button', name='查看完整 Key').click()
        expect(self.page.locator('.account-key-agent code')).to_have_text(
            'test-key-never-copy-into-prompts'
        )
        quick = self.page.locator('.agent-start')
        expect(quick.locator('li')).to_have_count(3)
        expect(quick.get_by_role('link', name='下载 CLI')).to_have_attribute(
            'href', 'https://www.r0browser.com/download#cli-install'
        )
        quick.get_by_role('button', name='Windows 桌面').click()
        expect(quick).to_contain_text('自动安装 CLI 并添加到 PATH')
        expect(quick).to_contain_text('添加用户变量')
        quick.get_by_role('button', name='复制命令').click()
        self.assertEqual(self.page.evaluate('window.copiedText'), 'r0browser auth status --json')
        for name, shell in [('PowerShell', 'Read-Host'), ('Linux · Bash', 'read -rs')]:
            quick.get_by_role('button', name=name).click()
            quick.get_by_role('button', name='复制命令').click()
            content = self.page.evaluate('window.copiedText')
            self.assertIn(shell, content)
            self.assertIn('R0_API_KEY', content)
            self.assertIn('r0browser auth status --json', content)
            self.assertNotIn('test-key', content)
        for choice, expected in [('检查连接', '操作'), ('操作浏览器', '已有环境')]:
            quick.get_by_role('button', name=choice, exact=True).click()
            quick.get_by_role('button', name='复制 Agent 指令').click()
            prompt = self.page.evaluate('window.copiedText')
            self.assertIn('r0browser agent --json', prompt)
            self.assertIn(expected, prompt)
            self.assertNotIn('test-key', prompt)
        expect(quick).to_contain_text('r0browser init --json')
        more = self.page.locator('.agent-more')
        expect(more.locator('dl')).not_to_be_visible()
        more.locator('summary').click()
        expect(more.locator('dl')).to_contain_text('0.3.2')
        expect(more.get_by_role('button', name='导出 SKILL.md')).to_be_visible()
        for width in (1440, 1024, 920):
            self.page.set_viewport_size({'width': width, 'height': 850})
            self.assertTrue(quick.evaluate('(e) => e.scrollWidth <= e.clientWidth'))

    def test_offline_cli_guide(self):
        self.open_agent()
        page = self.page
        page.evaluate("""Object.defineProperty(navigator, 'clipboard', {value: {
            writeText: async text => { window.copiedText = text; }
        }})""")
        page.get_by_role('button', name='Linux · Bash').click()
        entry = page.get_by_role('button', name='CLI 使用文档', exact=True)
        entry.click()
        guide = page.get_by_role('dialog', name='CLI 使用文档')
        expect(guide.locator('[aria-current=location]')).to_contain_text('安装与自检')
        expect(guide.locator('.cli-chapter')).to_have_count(13)
        expect(guide).not_to_contain_text('test-key')
        platform = guide.get_by_label('命令平台')
        expect(platform).to_have_value('linux')
        expect(guide.locator('#auth')).to_contain_text('read -rsp')
        guide.locator('a[href="#browser"]').click()
        expect(guide.locator('#browser > h2')).to_be_in_viewport()
        platform.select_option('windows')
        search = guide.get_by_label('搜索文档')
        search.fill('r0btest')
        expect(guide.locator('#docker')).to_contain_text('r0browser:latest')
        search.fill('browser connect PROFILE_ID')
        command = guide.locator('.cli-example', has_text='browser connect PROFILE_ID')
        command.get_by_role('button').click()
        self.assertEqual(
            page.evaluate('window.copiedText'),
            r'.\r0browser.exe browser connect PROFILE_ID --json',
        )
        search.fill('session_expired')
        expect(guide.locator('#troubleshooting')).to_be_in_viewport()
        search.fill('no_such_command')
        expect(guide.get_by_role('status')).to_contain_text('没有匹配')
        guide.get_by_label('清空搜索').click()
        expect(guide.locator('.cli-chapter')).to_have_count(13)
        for width in (1440, 920):
            page.set_viewport_size({'width': width, 'height': 760})
            self.assertTrue(guide.evaluate('e => e.scrollWidth <= e.clientWidth'))
        page.keyboard.press('Escape')
        expect(guide).not_to_be_visible()
        expect(entry).to_be_focused()
        expect(page.locator('.agent-start')).to_contain_text('read -rsp')

    def test_english_setup_and_missing_cli(self):
        self.cli_installed = False
        self.page.evaluate("localStorage.setItem('r0-manager-language', 'en')")
        self.page.reload()
        self.page.get_by_role('button', name='AI & Automation', exact=True).click()
        expect(self.page.locator('h1')).to_have_text('AI & Automation.')
        expect(self.page.locator('.topbar strong').first).to_have_text('AI & Automation')
        expect(self.page.get_by_role('heading', name='Quick start')).to_be_visible()
        expect(self.page.locator('.agent-more summary')).to_contain_text('Not found in PATH')
        self.page.get_by_role('button', name='Windows desktop').click()
        expect(self.page.locator('.agent-start')).to_contain_text(
            'include the CLI and add it to PATH'
        )
        expect(self.page.locator('.agent-start')).to_contain_text('Add a user variable')
        expect(self.page.locator('.agent-start')).not_to_contain_text('配置')
        expect(self.page.get_by_role('link', name='Download CLI')).to_be_visible()
        self.page.get_by_role('button', name='CLI user guide').click()
        guide = self.page.get_by_role('dialog', name='CLI user guide')
        expect(guide).to_contain_text('Install and verify')
        expect(guide).not_to_contain_text('授权')
        guide.get_by_role('button', name='Close', exact=True).click()
        expect(guide).not_to_be_visible()

    def test_task_controls_stay_visible(self):
        self.tasks = [
            {
                'profile_id': 'env',
                'task_id': 'test',
                'state': 'active',
                'last_action': 'connect',
                'updated_at': 1700000000,
            }
        ]
        self.open_agent()
        task = self.page.locator('.agent-task')
        expect(task).to_be_visible()
        self.assertLess(
            task.bounding_box()['y'], self.page.locator('.agent-start').bounding_box()['y']
        )
        task.get_by_role('button', name='暂停', exact=True).click()
        expect(task.get_by_role('button', name='继续', exact=True)).to_be_visible()

    def test_changed_build_reloads_once_after_outage(self):
        self.revision = '1' * 64
        self.page.reload()
        self.open_agent()
        self.status = 503
        self.revision = '2' * 64
        with self.page.expect_response('**/api/ui-version'):
            self.page.evaluate("window.dispatchEvent(new Event('focus'))")
        self.assertEqual(self.documents, 1)
        self.status = 200
        with self.page.expect_navigation(timeout=7000):
            self.page.evaluate("window.dispatchEvent(new Event('focus'))")
        expect(self.page.locator('meta[name=r0-ui-build]')).to_have_attribute(
            'content', self.revision
        )
        self.open_agent()
        with self.page.expect_response('**/api/ui-version'):
            self.page.evaluate("window.dispatchEvent(new Event('focus'))")
        expect(self.page.locator('.agent-start')).to_be_visible()
        self.assertEqual(self.documents, 2)

    def test_version_checks_also_run_before_login(self):
        self.signed_in = False
        self.revision = '1' * 64
        self.page.add_init_script("Object.defineProperty(document, 'hidden', {value: true})")
        self.page.reload()
        expect(self.page.locator('input[type=password]').first).to_be_visible()
        self.revision = 'a' * 64
        expect(self.page.locator('meta[name=r0-ui-build]')).to_have_attribute(
            'content', self.revision, timeout=6500
        )
        self.assertEqual(self.documents, 2)


for _name in dir(fixtures.KernelNavigationTests):
    if _name.startswith('test_'):
        setattr(AIAutomationTests, _name, None)
