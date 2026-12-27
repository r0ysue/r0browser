import { launch } from 'r0browser/puppeteer';

const browser = await launch();
try {
  const page = await browser.newPage();
  await page.goto('data:text/html,<title>R0Browser example</title>');
  console.log(await page.title());
  await page.close();
} finally {
  await browser.close();
}
