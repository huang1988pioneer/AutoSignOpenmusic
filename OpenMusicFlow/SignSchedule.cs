using System.Globalization;

namespace OpenMusicFlow;

internal static class SignSchedule
{
    public const string Pending = "按「更新執行結果」查看暫停原因與下次自動執行時間。";

    public static string Describe(DateTimeOffset now, string markers)
    {
        var local = GitHubActionsService.TaipeiTime(now);
        var next = local.Date.AddHours(9).AddMinutes(27);
        while (next <= local.DateTime) next = next.AddHours(12);
        var resume = local.Date.AddDays(1 - local.Day).AddMonths(1).AddHours(9).AddMinutes(27);
        var prefix = "openmusic-until-" + resume.ToString("yyyy-MM-dd", CultureInfo.InvariantCulture) + "-";
        var names = markers.Split('\n', StringSplitOptions.TrimEntries).ToHashSet();
        var groups = Enumerable.Range(1, AccountProfile.Count)
            .GroupBy(i => names.Contains(prefix + i + "-absent") ? "目前沒有簽到活動"
                : names.Contains(prefix + i) ? "已達 7 天簽到上限" : "")
            .Where(group => group.Key.Length > 0)
            .Select(group => $"{group.Key}　{string.Join("、", group.Select(i => $"#{i:00}"))}")
            .ToArray();
        if (groups.Length == 0)
            return $"目前無暫停紀錄　·　下次自動執行預定於 {next:yyyy/MM/dd HH:mm}";
        return $"暫停帳號下次自動執行　{resume:yyyy/MM/dd HH:mm}\n"
            + string.Join("\n", groups) + $"\n未暫停帳號的下一個排程　{next:yyyy/MM/dd HH:mm}";
    }
}
