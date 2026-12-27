import asyncio

from r0browser import launch_async


async def main():
    async with await launch_async() as browser:
        page = await browser.new_page()
        await page.goto('data:text/html,<title>R0Browser example</title>')
        print(await page.title())
        await page.close()


if __name__ == '__main__':
    asyncio.run(main())
