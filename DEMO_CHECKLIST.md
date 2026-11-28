# NotePilot — 12/15 期末 Demo 檢核清單

## 1. 核心功能與 Feature Toggles（開關實驗）
- [ ] FastAPI + Jinja2 網頁應用可順利啟動並正常渲染畫面
- [ ] `ai_quiz_generator`（一鍵生成 3 題小測驗）與 `ai_structured_summary_v2`（核心概念 + 考點對比表）皆可正常切換 ON / OFF
- [ ] 開關為 ON 與 OFF 時，前端畫面與使用者操作流程顯示符合預期
- [ ] 功能開關為 OFF 時，直接呼叫後端對應 API 會被伺服器阻擋並回傳 `403`

## 2. 安全性、權限與工作流程（A10 & A11）
- [ ] 儲存庫中沒有寫死任何 API 金鑰或機密資訊（使用 `.env` 與 GitHub Secrets 管理）
- [ ] 身分驗證、角色權限與伺服器端開關雙重檢查邏輯清楚且經過測試
- [ ] 套件清單（`requirements.txt`）、Dependabot 與 Push Protection 狀態已確認並說明
- [ ] `main` 分支規則、PR 審查流程與 CI 狀態檢查運作正常

## 3. Demo 演示與備案準備（12 月 15 日）
- [ ] 三人簡報分工、每位成員上台時間分配與投影片內容已定案
- [ ] 完整演練一次 Demo 流程（瀏覽筆記 → 切換開關 ON/OFF → 測試小測驗／摘要 → 驗證後端阻擋）
- [ ] 已準備好操作截圖或錄影備案，避免現場網路或外部 API 突發狀況影響展示
