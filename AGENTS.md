# AutoSignOpenmusic 專案指引

## 自動提交與發布

- 依照 [agent.md](agent.md) 的規則，每次完成本專案的變更後，執行相關測試，自動提交並推送至 https://github.com/huang1988pioneer/AutoSignOpenmusic 的 `main`。使用者明確要求暫不提交或推送時，依當次要求處理。
- 更新桌面程式或打包流程後，確認 GitHub Actions 自動發布 Windows、macOS 與 Linux 套件。查核版本、目標提交、下載檔及 SHA-256，回報 Release 連結和實測範圍。

## Avalonia 桌面應用程式

- 啟動、登入、背景作業和結束時只顯示使用者需要的 GUI。進度與錯誤放在程式內，不得開啟或殘留終端機、命令提示字元、PowerShell 或輔助程序視窗。使用者主動要求的登入瀏覽器、檔案選擇器和功能視窗可以正常顯示。
- macOS 交付可從 Finder 雙擊的自包含 `.app`，保留完整套件與 App 圖示。桌面只放一個 App，不放裸執行檔、DLL 或啟動腳本。
- Windows 使用 `WinExe`。呼叫 CLI 或本機服務時直接啟動程序，設定 `UseShellExecute = false`、`CreateNoWindow = true`，按需擷取輸出與錯誤。其他平台同樣避免透過終端機啟動。
- 交付前從實際桌面入口測試啟動與結束，確認沒有多開或殘留主控台視窗。未能實測的平台要說明驗證範圍。除非使用者明確要求命令列模式，否則遵循上述預設。
