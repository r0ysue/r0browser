using R0Browser;

await using var browser = await Launcher.LaunchAsync();
var page = await browser.NewPageAsync();
await page.GotoAsync("data:text/html,<title>R0Browser example</title>");
Console.WriteLine(await page.TitleAsync());
await page.CloseAsync();
