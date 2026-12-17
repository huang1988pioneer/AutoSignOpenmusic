using System.Security.Cryptography;
using System.Text.Json;
using System.Text.RegularExpressions;

namespace OpenMusicFlow;

internal sealed record AccountBalance(int Number, decimal? Points, int? SameAs = null,
    bool AliasMatched = false, bool NeedsLogin = false)
{
    public string Display => Points is { } value ? $"{value:0.#} 點"
        : SameAs is { } other ? $"同 #{other:00} · " + (AliasMatched ? "請換帳號" : "請核對")
        : NeedsLogin ? "請重新登入" : "查詢失敗";
}

internal sealed record BalanceReport(AccountBalance[] Accounts)
{
    public int Counted => Accounts.Count(item => item.Points.HasValue);
    public decimal? Total => Counted == 0 ? null : Accounts.Sum(item => item.Points);
    public bool IsPartial => Counted != Accounts.Length;

    public static BalanceReport Decrypt(RSA key, string log)
    {
        var match = Regex.Match(log, @"OPENMUSIC_BALANCES_V1 ([A-Za-z0-9+/]{683}=)(?=\s|$)");
        if (!match.Success) throw new InvalidOperationException("尚未收到加密點數報告，請重新查詢。");
        var data = key.Decrypt(Convert.FromBase64String(match.Groups[1].Value), RSAEncryptionPadding.OaepSHA256);
        using var document = JsonDocument.Parse(data);
        var slots = document.RootElement;
        if (slots.ValueKind != JsonValueKind.Array || slots.GetArrayLength() != AccountProfile.Count)
            throw new InvalidDataException("點數報告格式有誤，請確認 App 和儲存庫版本。");

        var accounts = new List<AccountBalance>();
        for (var i = 0; i < slots.GetArrayLength(); i++)
        {
            var slot = slots[i];
            if (slot.ValueKind == JsonValueKind.Null) continue;
            if (slot.ValueKind == JsonValueKind.Number && slot.TryGetInt64(out var units) && units >= 0)
                accounts.Add(new(i + 1, units / 10m));
            else
            {
                var status = slot.ValueKind == JsonValueKind.String ? slot.GetString() : null;
                if (status?.Split(':') is ["same" or "match", var number] && int.TryParse(number, out var other)
                    && other is >= 1 and <= AccountProfile.Count && other != i + 1)
                    accounts.Add(new(i + 1, null, other, status.StartsWith("match:", StringComparison.Ordinal)));
                else
                    accounts.Add(new(i + 1, null, NeedsLogin: status == "login"));
            }
        }
        return new(accounts.ToArray());
    }
}
