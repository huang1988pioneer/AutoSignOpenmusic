using Xunit;

namespace OpenMusicFlow.Tests;

// PATH is process-wide. Keep this test isolated from other subprocess tests.
[CollectionDefinition("Finder environment", DisableParallelization = true)]
public sealed class FinderEnvironmentCollection { }

[Collection("Finder environment")]
public sealed class CommandRunnerTests
{
    [Fact]
    public async Task FinderCanRunInstalledGitHubCliWithOnlySystemDirectoriesOnPath()
    {
        if (!OperatingSystem.IsMacOS() ||
            !(File.Exists("/opt/homebrew/bin/gh") || File.Exists("/usr/local/bin/gh"))) return;

        const string finderPath = "/usr/bin:/bin:/usr/sbin:/sbin";
        var previous = Environment.GetEnvironmentVariable("PATH");
        try
        {
            Environment.SetEnvironmentVariable("PATH", finderPath);
            var version = await new CommandRunner().RunAsync("gh", ["--version"], null, CancellationToken.None);
            Assert.StartsWith("gh version ", version);
            Assert.Equal(finderPath, Environment.GetEnvironmentVariable("PATH"));
        }
        finally
        {
            Environment.SetEnvironmentVariable("PATH", previous);
        }
    }
}
