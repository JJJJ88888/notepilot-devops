# NotePilot — 12/15 期末 Demo 驗收與端到端（E2E）測試紀錄表

> **用途**：供團隊於功能整合後進行全流程端到端驗收與留存測試證據（對應 `DEMO_CHECKLIST.md` 與核心功能規格）。  
> **測試日期**：`2026/12/9(預定)` ｜ **測試環境**：`Local FastAPI / Demo 環境` ｜ **執行人員**：`SIYU404`

---

## 一、 測試總覽紀錄表

| 案例編號 | 測試模組 | 測試情境與操作步驟 | 預期結果 | 實際結果 | 狀態（Pass / Fail / Pending） | 證據（截圖／PR／備註） |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **TC-01** | 多格式輸入與儲存 | 輸入純文字及分別上傳 `.ppt`/`.pptx`、`.docx`、`.jpg` 檔案，確認來源預覽與 SQLite 寫入 | 正確萃取出文字並顯示「目前套用筆記來源預覽」，重整頁面後資料仍保留 | 目前僅能使用整理過的資料輸入，才能產出完美的筆記 | `Pending` | |
| **TC-02** | 開關狀態：`ON` | 將 `ai_quiz_generator` 與 `ai_structured_summary_v2` 設為 `ON`，以已授權學生身分操作 | 畫面正常顯示測驗與結構化摘要按鈕，可順利生成內容 | 完成 | `Pending` | <img width="845" height="663" alt="image" src="https://github.com/user-attachments/assets/9a0733f7-89f1-4e04-b20c-7c565aa86951" /> <img width="817" height="428" alt="image" src="https://github.com/user-attachments/assets/406e5238-331e-40b4-8d06-4026427987da" /> |
| **TC-03** | 開關狀態：`OFF`（UI 與防殘留） | 將開關切換為 `OFF` 後重新載入或檢視畫面 | 隱藏一般功能入口，顯示「開關已關閉、不保留舊結果」提示，不殘留舊測驗結果 | 完成 | `Pending` | <img width="812" height="302" alt="image" src="https://github.com/user-attachments/assets/b2e09cdc-36e1-4d6c-a08d-6f3da97fc600" /> |
| **TC-04** | 安全與權限阻擋（`401/403`） | 未登入或開關為 `OFF` 時，直接呼叫後端受保護 API（如測驗／摘要端點） | 伺服器端直接阻擋並回傳 HTTP `401` 或 `403`，不回傳生成資料 | 完成 | `Pending` | <img width="430" height="76" alt="image" src="https://github.com/user-attachments/assets/05f72d46-4e78-4c2d-bc16-8cfa72f72fa0" /> |
| **TC-05** | 動態 3 題小測驗（重按換題） | 使用同一份筆記連續點擊「重新生成不同題目」兩次以上 | 每次皆產出 3 題測驗，且題幹／考點切角與前次不同，無空白或格式錯誤 | 完成 | `Pending` | <img width="786" height="777" alt="螢幕擷取畫面 2026-12-13 143805" src="https://github.com/user-attachments/assets/f13fb641-95c8-421e-bc9f-88e095b7f444" /><img width="770" height="753" alt="image" src="https://github.com/user-attachments/assets/bab72812-c85d-4e6e-93ea-a015350b4416" /> |
| **TC-06** | 結構化摘要與考點對比表 | 執行結構化摘要並嘗試空白輸入防呆測試 | 正常輸出核心概念與考點對比表；空白輸入時顯示防呆提示且不報錯 | 完成 | `Pending` | <img width="843" height="353" alt="image" src="https://github.com/user-attachments/assets/b25ef6ad-1af4-44e1-ac92-f04646ce7220" />|
| **TC-07** | 收藏資料夾功能 | 將整理後的摘要與考點對比表存入指定「收藏資料夾」，再進入資料夾檢視 | 成功存入 SQLite，開啟對應資料夾可完整檢視已收藏內容 | 完成 | `Pending` | <img width="922" height="503" alt="image" src="https://github.com/user-attachments/assets/b94f16d5-91b8-4bc5-8b46-7d5f4fa53a50" /> |
| **TC-08** | 反白文字內建 AI 詢問 | 在筆記摘要或測驗題目中反白選取文字，點擊「詢問內建 AI」並送出問題 | 結合當前筆記上下文給出清楚解釋，且動態內容經過安全跳脫處理 | 目前僅會依照輸入之內容產生回覆 | `Pending` | <img width="617" height="431" alt="image" src="https://github.com/user-attachments/assets/2e73cbf7-d5e1-48cf-a5d9-cf7bc16ae726" /> |
| **TC-09** | 一鍵加入題庫與刷題模式 | 將測驗題目「一鍵加入題庫」，切換至題庫頁進行刷題作答 | 題目成功存入題庫，刷題模式可正常作答、對答案與檢視解析 | 完成 | `Pending` | <img width="1423" height="690" alt="image" src="https://github.com/user-attachments/assets/dc41cddb-61ac-4697-bc35-28bf437eea42" /> |
| **TC-10** | 擴充功能：個人化知識圖譜 | 開啟個人化知識圖譜頁面檢視多份筆記關聯 | 正常顯示概念節點與關聯圖，並提供相關複習排程建議 | 完成 | `Pending` |<img width="1457" height="712" alt="image" src="https://github.com/user-attachments/assets/15bf5c13-bc5d-44d4-bde1-8b484f609456" /> |
| **TC-11** | DevOps 與 CI 治理檢查 | 檢查 `.env` 未進版控、`flags.json` 格式合法及 GitHub Actions `check` 狀態 | Git 無洩漏機密，CI 檢查全數綠燈通過 | 完成 | `Pending` | |

---

## 二、 異常與待修正追蹤（Issue Tracker）

| 發現日期 | 關聯案例編號 | 問題描述 | 負責修正人員 | 對應 Issue / PR | 複測結果 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| | | | | | |
