using R0Browser;

await using var browser = await Launcher.LaunchAsync();
var page = await browser.NewPageAsync();
await page.SetContentAsync("<title>R0Browser example</title>");
Console.WriteLine(await page.TitleAsync());
await page.CloseAsync();
