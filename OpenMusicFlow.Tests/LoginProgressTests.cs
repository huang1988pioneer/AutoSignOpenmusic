using System.Collections.Concurrent;
using Microsoft.Playwright;
using Xunit;

namespace OpenMusicFlow.Tests;

public class LoginProgressTests
{
    [Theory]
    [InlineData("https://www.openmusic.ai/register/verification?email=fixture", "Activate Account")]
    [InlineData("https://www.openmusic.ai/login", "Sign In")]
    [InlineData("https://www.openmusic.ai/reset-password", "Account password not set")]
    [InlineData("https://accounts.google.com/v3/signin/rejected?state=fixture", "Google 已拒絕")]
    [InlineData("https://accounts.google.com.evil.invalid/v3/signin/rejected", "等待")]
    public void ShowsOnlyCurrentStepWithoutPrivateParameters(string url, string expected)
    {
        var text = PlaywrightLoginService.DescribeStep([url]);
        Assert.Contains(expected, text);
        Assert.DoesNotContain("fixture", text);
    }

    [Fact]
    public void GoogleRejectionOverridesLoginPageWhilePopupIsOpen()
    {
        Assert.Contains("一般瀏覽器", PlaywrightLoginService.DescribeStep([
            "https://www.openmusic.ai/login", "https://accounts.google.com/v3/signin/rejected"
        ]));
    }

    private sealed class Messages : ConcurrentQueue<string>, IProgress<string>
    {
        public void Report(string message) => Enqueue(message);
    }

    [BrowserSmokeFact]
    [Trait("Category", "BrowserSmoke")]
    public async Task RegistrationVerificationDoesNotWaitSilently()
    {
        using var playwright = await Playwright.CreateAsync();
        await using var browser = await playwright.Chromium.LaunchAsync(new()
        {
            Headless = true, Channel = Environment.GetEnvironmentVariable("OPENMUSIC_SMOKE_CHANNEL") ?? "chrome"
        });
        await using var context = await browser.NewContextAsync();
        await context.RouteAsync("**/*", route => route.FulfillAsync(new()
        {
            ContentType = "text/html", Body = "<h1>Finish Registration</h1><button>Activate Account</button>"
        }));
        var page = await context.NewPageAsync();
        await page.GotoAsync("https://www.openmusic.ai/register/verification?email=fixture@example.test");
        var messages = new Messages();
        using var stop = new CancellationTokenSource(TimeSpan.FromSeconds(2));
        await Assert.ThrowsAnyAsync<OperationCanceledException>(() =>
            PlaywrightLoginService.WaitForLoginAsync(context, 1, messages, stop.Token));
        Assert.Contains(messages, line => line.Contains("註冊") && line.Contains("Activate Account"));
        Assert.DoesNotContain(messages, line => line.Contains("fixture@"));
    }
}
