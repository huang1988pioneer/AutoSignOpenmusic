# 自動提交與 GitHub Releases

1. 每次完成 AutoSignOpenmusic 的修改，檢查差異、執行相關測試，自動建立 Git commit 並推送至 [huang1988pioneer/AutoSignOpenmusic](https://github.com/huang1988pioneer/AutoSignOpenmusic) 的 `main` 分支。若使用者明確要求保留在本機，依當次要求處理。
2. 核對遠端和分支，只提交本次工作。保留其他人的修改，不強制推送。不得提交密碼、Cookie、Token、個人設定、操作日誌或建置產物。
3. 推送後核對遠端提交。由 `.github/workflows/release.yml` 為桌面程式及打包流程的變更自動建立 GitHub Release，發布 Windows x64、macOS Apple Silicon 與 Intel、Linux x64 版本及 SHA-256 校驗檔。純文件與簽到排程變更不重新發布桌面程式。
4. 查核測試與發布結果，回報 Release 連結。失敗時先處理原因並重試，不覆寫已發布的版本或標籤。桌面交付遵循 [AGENTS.md](AGENTS.md)。
