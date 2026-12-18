# AutoSignOpenmusic

使用 **Avalonia + Playwright .NET** 管理 [OpenMusic AI](https://www.openmusic.ai/) 登入狀態，並透過 GitHub Actions 自動簽到領取獎賞點數。
簽到與領獎**只在 GitHub Actions 執行**（官方 HTTP API，非瀏覽器模擬）。
桌面工具提供一般瀏覽器手動驗證與獨立瀏覽器登入兩種方式。驗證成功後可將對應帳號的登入資料寫入 GitHub Actions Secrets。工具不儲存密碼或 Token 到設定檔。帳號 1 用 `OPENMUSIC_ACCESS_TOKEN`，帳號 2–33 用 `OPENMUSIC_ACCESS_TOKEN2` … `OPENMUSIC_ACCESS_TOKEN33`。沒設的編號會自動略過。

## 下載桌面版

從 [GitHub Releases 最新版](https://github.com/huang1988pioneer/AutoSignOpenmusic/releases/latest) 選擇對應套件。所有版本都包含 .NET 執行階段。管理 Actions 需要另行安裝並登入 [GitHub CLI](https://cli.github.com/)。

| 平台 | 下載檔 | 啟動方式 |
| --- | --- | --- |
| Windows x64 | [ZIP](https://github.com/huang1988pioneer/AutoSignOpenmusic/releases/latest/download/OpenMusicFlow-win-x64.zip) | 解壓全部內容後，雙擊 `OpenMusicFlow.exe` |
| macOS Apple Silicon | [ZIP](https://github.com/huang1988pioneer/AutoSignOpenmusic/releases/latest/download/OpenMusicFlow-osx-arm64.zip) | 使用 Finder 解壓並開啟完整的 `OpenMusic Flow.app` |
| macOS Intel | [ZIP](https://github.com/huang1988pioneer/AutoSignOpenmusic/releases/latest/download/OpenMusicFlow-osx-x64.zip) | 使用 Finder 解壓並開啟完整的 `OpenMusic Flow.app` |
| Debian / Ubuntu x64 | [DEB](https://github.com/huang1988pioneer/AutoSignOpenmusic/releases/latest/download/OpenMusicFlow-linux-x64.deb) | 安裝後從應用程式選單開啟 |
| 其他 Linux x64 | [tar.gz](https://github.com/huang1988pioneer/AutoSignOpenmusic/releases/latest/download/OpenMusicFlow-linux-x64.tar.gz) | 解壓後保留整個目錄，開啟其中的 `OpenMusicFlow` |

下載後可用 [SHA256SUMS.txt](https://github.com/huang1988pioneer/AutoSignOpenmusic/releases/latest/download/SHA256SUMS.txt) 核對檔案。macOS 套件採臨時簽署，未經 Apple 公證。Windows 版本未使用發行者憑證簽署。Linux 需要桌面環境與系統圖形函式庫。

### 自動發布

當 `main` 收到桌面程式、桌面測試、打包腳本或 [發布工作流程](.github/workflows/release.yml) 的更新，GitHub Actions 會在三個平台分別測試與打包。五份套件皆通過檢查後，才會以該次提交建立 `v1.1.<工作流程執行編號>` 版本與校驗檔。純文件或簽到腳本變更不觸發桌面發布。如需手動發版，可從 [OpenMusic Flow releases](https://github.com/huang1988pioneer/AutoSignOpenmusic/actions/workflows/release.yml) 選擇 `main` 執行。發布工作不使用 OpenMusic 帳號或登入資料。

## 原理（已逆向驗證）

| 步驟 | 方法與路徑 | 狀態 |
|---|---|---|
| 身分 | 帶 `OPENMUSIC_ACCESS_TOKEN` cookie（瀏覽器登入後複製這一個值） | ✅ 與官網相同 session |
| 讀點數 | `GET /common-api/v1/user`（`permissions_quota`、`user_credit_balances`） | ✅ |
| 簽到狀態 | `GET /api/activity/check-in/status?entry=refresh` | ✅（未登入回 `activity_available: true`, `login_required: true`） |
| 領獎 | `POST /api/activity/check-in/claim`，body `{activity_id}` | ✅ 來自懶載入 chunk `MobileAccountActions` / `CheckInRewardsDialog` |

Google / Apple 帳號也可以：在瀏覽器登入後複製 cookie 即可，不必 Email + 密碼。

領獎回應看 `data.rewardGranted`（剛領到）或 `data.alreadyCheckedIn`（今天已領）。
狀態裡 `today_checked_in: true` 時腳本會直接當成功、不再 POST。

## 快速開始（手動設定 Cookie）

也可以使用下方桌面工具，自動擷取 Cookie 並寫入 Secret。

1. 用瀏覽器登入 [openmusic.ai](https://www.openmusic.ai/)。
2. `F12` → **Application** → **Cookies** → `https://www.openmusic.ai` → 只複製 **`OPENMUSIC_ACCESS_TOKEN` 的 Value**（一個值）。
3. 到 repo **Settings → Secrets and variables → Actions** 新增 Secret（最多 33 個帳號）：

   | Secret | 貼什麼 |
   |---|---|
   | `OPENMUSIC_ACCESS_TOKEN` | 帳號 1 剛才複製的 token 值 |
   | `OPENMUSIC_ACCESS_TOKEN2` … `OPENMUSIC_ACCESS_TOKEN33` | 帳號 2–33 各自的 token 值；沒設的編號會自動略過 |

   選填（一般不用設，僅帳號 1）：`OPENMUSIC_COOKIES`、`CHECKIN_ENDPOINT`、`CHECKIN_BODY_JSON`、`ALREADY_CLAIMED_CODES`

4. 到 **Actions → OpenMusic daily autosign → Run workflow** 手動跑一次。

### 每日簽到與七天上限

每天台北時間 **09:27、21:27**（UTC 01:27、13:27）執行。當天已簽到就不再領獎。每週的 Playwright 登入驗證維持手動執行。

- 第七天已領取時，等到下一個簽到日再確認。若第八天仍可領取，會照常簽到。
- 若網站回報已累計 7 天、活動完成、今天尚未簽到且不可再簽，並且沒有後續獎勵，該帳號會等到**下個月 1 日**再確認。登入失效、請求失敗和暫時不可簽都不會觸發順延。
- 若已登入且服務明確回報無簽到活動、今天未簽、沒有活動 ID 或可領取訊號，該帳號也會暫停到下月 1 日台北時間 09:27。儀表板按「更新執行結果」可查看暫停原因與預定時間，GitHub Actions 可能延遲啟動。
- GitHub Actions 用 `openmusic-until-YYYY-MM-01-帳號編號` 成品記錄下次檢查日，無活動時加上 `-absent` 後綴，不保存登入資料。排程和手動執行都會先過濾等待中的帳號。全部等待時只執行帳號篩選，不連線到 OpenMusic。月初舊記錄自動失效，若需提早重查，可刪除該帳號的順延成品後手動執行。

另外，獨立的稽核排程設定在每天台北 **04:27**（UTC `20:27`），啟用後會跑 `Check Token Secret Duplicates`，比對 `OPENMUSIC_ACCESS_TOKEN` … `OPENMUSIC_ACCESS_TOKEN33` 是否有相同值；重複或全部未設定都會失敗。可從 **Actions → Check Token Secret Duplicates → Run workflow** 手動執行。
分鐘 `27` 已於 2026-09-04 核對，不與五個參考專案當時的 cron 分鐘重複；完整對照見 [排程參考](docs/reference-schedules.md)。GitHub 實際啟動時間可能因排隊而延後。
新排程需將 `.github/workflows/autosign.yml` 與 `.github/workflows/check-token-secret-duplicates.yml` 推送到目標儲存庫的預設分支，並啟用 Actions 才會生效。
workflow 只會對有設 Secret 的編號開 job（帳號 1 = `OPENMUSIC_ACCESS_TOKEN`，其餘 = `OPENMUSIC_ACCESS_TOKEN{N}`），一次最多並行 5 個帳號。Cookie 過期時 Actions 會失敗，重新複製貼上對應 Secret 即可。

請勿把 token 提交到 Git。過期後再從瀏覽器複製一次、更新對應編號的 Secret 即可。

## 桌面工具（Windows、macOS、Linux）

**OpenMusic Flow** 使用 Avalonia 11.3.6、.NET 8 與 Microsoft.Playwright 1.58.0。介面參考 [Digen](https://github.com/huang1988pioneer/AutoSignDigen)、[OiiOii](https://github.com/huang1988pioneer/AutoSignOiiOii)、[MindVideo](https://github.com/huang1988pioneer/AutoSignMindVideo)、[LitVideo](https://github.com/huang1988pioneer/AutoSignLitVideo)、[Musicful](https://github.com/huang1988pioneer/AutoSignMusicful)，分為三頁：

- **簽到總覽** 可手動簽到、查詢各帳號結果及實際剩餘點數。連續成功日與每月估算仍依最近 100 次執行的台北日期計算。
- **帳號設定**：管理、搜尋 33 個槽位的別名與 Email，並直接跳至對應帳號登入。
- **更新登入狀態** 使用 OpenMusic 的帳號 API 驗證身分。預設採用一般瀏覽器，也可以使用獨立瀏覽器擷取登入狀態。

### 查詢全部帳戶的剩餘點數

在「簽到總覽」按「查詢實際點數」。App 會透過 [balances.yml](.github/workflows/balances.yml) 唯讀查詢所有已設定的帳號，含暫緩簽到的帳號。這項操作不會領獎，也不會修改排程。需有執行工作流程的權限，並使用能回傳執行網址的 GitHub CLI。

- 每個帳戶依 OpenMusic 側欄的方式換算，將第一筆 `permissions_quota.remaining` 與第一筆 `user_credit_balances.credits` 相加後除以 10。顯示的是查詢時的可用餘額，歷來用掉的點數不計入。
- 同一個 OpenMusic 帳戶只計一次。若登入信箱前綴只符合其中一個預設工作名稱，會將點數歸入該槽位。其他重複槽位會標示需要核對或更換帳號。若有查詢失敗或需要重新登入的槽位，畫面只列出可確認的小計。
- 查詢只使用已設定的登入 Cookie。若提示重新登入，請至「更新登入狀態」選對編號、確認信箱後再寫入 Secret，回到總覽重新查詢。
- 每次查詢產生一次性金鑰。工作流程僅輸出加密的結果，App 在本機解密，關閉後不保留私鑰或餘額。一般簽到的公開紀錄也會隱藏點數。

已知帳號對應：

| 帳號 | 預設別名 | GitHub Secret |
| --- | --- | --- |
| 01 | `goldshoot0720` | `OPENMUSIC_ACCESS_TOKEN` |
| 02 | `abuhg17` | `OPENMUSIC_ACCESS_TOKEN2` |
| 03 | `huang1988pioneer` | `OPENMUSIC_ACCESS_TOKEN3` |
| 04 | `samafengtu` | `OPENMUSIC_ACCESS_TOKEN4` |
| 05 | `fengtusama` | `OPENMUSIC_ACCESS_TOKEN5` |
| 06 | `tushenbyfengbro` | `OPENMUSIC_ACCESS_TOKEN6` |
| 07 | `fengwithting0831` | `OPENMUSIC_ACCESS_TOKEN7` |
| 08 | `fengwithfeng1127` | `OPENMUSIC_ACCESS_TOKEN8` |
| 09 | `fengwithtu1127` | `OPENMUSIC_ACCESS_TOKEN9` |
| 10 | `akaonda333` | `OPENMUSIC_ACCESS_TOKEN10` |
| 11 | `engdictatorf` | `OPENMUSIC_ACCESS_TOKEN11` |
| 12 | `fengtuprinfo` | `OPENMUSIC_ACCESS_TOKEN12` |
| 13 | `fbussinesseng` | `OPENMUSIC_ACCESS_TOKEN13` |
| 14 | `flottojackpoteng` | `OPENMUSIC_ACCESS_TOKEN14` |
| 15 | `feng33feng35feng3` | `OPENMUSIC_ACCESS_TOKEN15` |
| 16 | `chbondg2` | `OPENMUSIC_ACCESS_TOKEN16` |

桌面工具會預先顯示上述別名，workflow 的 Job 名稱也會顯示對應帳號名稱。

開發執行需 .NET 8 SDK。GitHub 操作需安裝 [GitHub CLI](https://cli.github.com/)，並先執行 `gh auth login`；寫入 Secrets 的 GitHub 身分需有目標儲存庫的 Actions Secrets 寫入權限。

```bash
dotnet run --project OpenMusicFlow/OpenMusicFlow.csproj -c Release
```

1. 上方輸入自己的 `owner/repository` 或 GitHub 儲存庫網址，按「檢查連線」及「儲存設定」。從 checkout 啟動時也可按「自動偵測」；發布後的程式可使用已儲存的儲存庫設定。
2. 在「帳號設定」編輯標籤並儲存，再到「更新登入狀態」選擇帳號槽位，核對儲存庫與 Secret 名稱。
3. **Google 或 Apple 登入**請選「一般瀏覽器」，按「開啟一般瀏覽器登入」。這會使用系統預設瀏覽器。也可以在常用瀏覽器開啟 [OpenMusic 登入頁](https://www.openmusic.ai/login)。登入後，在本機工具貼入自己的 `OPENMUSIC_ACCESS_TOKEN` 值，按「驗證帳號」。核對 Email 與目的地後，按「寫入 GitHub Secret」。此模式不會自動讀取瀏覽器資料或自動上傳。
4. **OpenMusic Email 登入**可改選「獨立瀏覽器」。Chrome／Edge 使用本機版本，Chromium／Firefox 的 Playwright 版本首次使用需按「安裝瀏覽器」。確認是否勾選自動寫入，再按「開始登入並擷取」。工具等待最多 10 分鐘，每次使用全新的工作階段，驗證成功會關閉該視窗。
5. 看到寫入成功後，可在「簽到總覽」按「立即執行簽到」。

若頁面顯示「Finish Registration」，目前仍在註冊流程。已有帳號請回登入頁。若出現「Account password not set」或 Google 拒絕該視窗，請使用一般瀏覽器以原登入方式登入。請勿將 Google 密碼、驗證碼或完整 Cookie 貼進工具，也不要在訊息或截圖中分享登入資料。

Token 僅暫存在記憶體；切換帳號／瀏覽器、取消或關閉工具會清除。寫入 Secrets 透過 `gh secret set` 的標準輸入傳遞，不把 Token 放在命令列參數或操作紀錄。上傳失敗時可以重試；請勿在 Secret 更新成功前關閉工具。

本機設定檔位於系統 ApplicationData 下的 `OpenMusicFlow/settings.json` 與 `accounts.json`（Windows：`%APPDATA%\OpenMusicFlow`），只包含儲存庫、瀏覽器選擇、估算參數、別名與 Email。舊版帳號標籤可直接沿用。

在 macOS 執行 `./scripts/package-macos.sh` 可為目前的 Mac 建立自包含的 `artifacts/OpenMusic Flow.app`，內含圖示、.NET 執行階段與 Playwright 驅動程式。套件使用本機臨時簽署，沒有 Apple 公證。請從 Finder 開啟完整的 App。若要重建，請指定新的輸出目錄，例如 `./scripts/package-macos.sh artifacts/v2`。

在 Windows 使用 PowerShell 建立自包含的 x64 ZIP（版本號可按需調整）：

```powershell
./scripts/package-windows.ps1 -Version 1.1.1
```

在 Debian / Ubuntu x64 使用 `./scripts/package-linux.sh 1.1.1` 建立 tar.gz 與 DEB。Windows、Linux 套件輸出至 `dist/`。解壓時需保留完整目錄，包含 Playwright 的 `.playwright` 驅動程式。獨立瀏覽器模式的 Chromium／Firefox 仍需在目標電腦安裝。

## 單元測試

`autosign.py` 只給 GitHub Actions 用。本機可跑 mock 測試（不碰真站、不登入）：

```bash
python -m unittest test_autosign test_check_token_duplicates
dotnet test OpenMusicFlow.Tests/OpenMusicFlow.Tests.csproj -c Release --filter "Category!=BrowserSmoke"
```

Python 簽到測試使用 stdlib，Python 3.10+ 即可。桌面測試使用假的登入與 GitHub 傳輸，以及 Avalonia Headless，驗證 33 個槽位、Secret 標準輸入、登入身分驗證、取消、儲存設定及畫面操作，不會更新真實 Secret。

## Playwright（GitHub Actions 驗證 API 形狀）

工作流 `Playwright login flow` 在 GitHub Actions 跑官方前端，用來確認登入 MD5 與簽到 status 路由。
另外提供可選的 .NET 瀏覽器冒煙測試，只開啟官網登入頁、檢查表單，不輸入帳密、不領獎、不更新 GitHub：

```powershell
$env:OPENMUSIC_BROWSER_SMOKE = '1'
dotnet test OpenMusicFlow.Tests/OpenMusicFlow.Tests.csproj -c Release --filter "Category=BrowserSmoke"
```

預設使用已安裝的 Chrome，可透過 `OPENMUSIC_SMOKE_CHANNEL=msedge` 選擇 Edge。選填 `OPENMUSIC_UI_ARTIFACTS` 可指定測試截圖輸出目錄。

## 風險

- 自動簽到可能違反站台 ToS，有鎖號風險，建議先用小號、確認點數有入帳再長期跑。
- 站台改版（換路徑、加驗證碼/Cloudflare）會讓腳本失效，Actions 紅了就代表要跟著改。
- Session cookie 會過期；過期後更新 GitHub Secrets 即可，不必改程式。
