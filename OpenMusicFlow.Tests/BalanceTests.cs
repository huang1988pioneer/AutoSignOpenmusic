using System.Security.Cryptography;
using System.Text.Json;
using Xunit;

namespace OpenMusicFlow.Tests;

public class BalanceTests
{
    [Fact]
    public async Task ReadsOnlyTheRequestedEncryptedReportAndSkipsDuplicateOrMissingBalances()
    {
        var runner = new BalanceRunner();
        var report = await new GitHubActionsService(runner).GetBalancesAsync("demo/music", CancellationToken.None);
        Assert.Equal(44.5m, report.Total);
        Assert.Equal(3, report.Counted);
        Assert.True(report.IsPartial);
        Assert.Equal(new[] { 1, 2, 3, 7, 8, 33 }, report.Accounts.Select(x => x.Number));
        Assert.Equal(0m, report.Accounts[2].Points);
        Assert.Equal(8, report.Accounts[3].SameAs);
        Assert.True(report.Accounts[3].AliasMatched);
        Assert.True(report.Accounts[1].NeedsLogin);
        Assert.Null(report.Accounts[^1].Points);
    }

    private sealed class BalanceRunner : ICommandRunner
    {
        private string? _encrypted;

        public Task<string> RunAsync(string executable, IReadOnlyList<string> arguments, string? workingDirectory,
            CancellationToken cancellationToken, string? standardInput = null, bool sensitive = false, TimeSpan? timeLimit = null)
        {
            Assert.Equal("gh", executable);
            Assert.Contains("demo/music", arguments);
            if (arguments[0] == "workflow")
            {
                Assert.Equal("balances.yml", arguments[2]);
                var field = arguments.Single(x => x.StartsWith("public_key="));
                using var publicKey = RSA.Create();
                publicKey.ImportSubjectPublicKeyInfo(Convert.FromBase64String(field["public_key=".Length..]), out _);
                var rows = new object?[33];
                rows[0] = 210;
                rows[1] = "login";
                rows[2] = 0;
                rows[6] = "match:8";
                rows[7] = 235;
                rows[32] = "unknown";
                _encrypted = Convert.ToBase64String(publicKey.Encrypt(JsonSerializer.SerializeToUtf8Bytes(rows),
                    RSAEncryptionPadding.OaepSHA256));
                return Task.FromResult("https://github.com/demo/music/actions/runs/12345\n");
            }
            Assert.Equal("12345", arguments[2]);
            return Task.FromResult(arguments[1] switch
            {
                "watch" => "",
                "view" => $"job\tstep\t2026-12-17T00:00:00Z OPENMUSIC_BALANCES_V1 {_encrypted}\n",
                _ => throw new Exception("Unexpected gh call")
            });
        }
    }
}
