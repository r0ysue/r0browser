from r0browser import launch

with launch() as browser:
    page = browser.new_page()
    page.set_content('<title>R0Browser example</title>')
    print(page.title())
    page.close()
