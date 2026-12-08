# NotePilot — AI-Powered Study Notes & Review Assistant

NotePilot 是一款結合 **DevSecOps 安全實作** 與 **假設驅動開發（HDD）** 的輕量級學習輔助系統，協助學生快速解析多格式課程筆記、整理考點、刷題練習與複習知識圖譜。

## 👥 Team Roster
- **陳思伃 (`@SIYU404`)** — Project Manager (PM)
- **楊心慈 (`@ywwxc06`)** — Developer (Security, AuthN/AuthZ, SCA & Guard)
- **張郁晨 (`@JJJJ88888`)** — Designer (UI/UX, SQLite, Multi-format Parsing, Cram Mode & Telemetry)

## ✨ Key Features
- **多格式與 PDF 解析引擎 (`note_engine.py`)**：支援 `.txt`、`.md`、`.pdf`、`.pptx`、`.docx`、`.jpg/.png`，自動濾除投影片重複頁首頁尾與修復中文斷字，並具備離線智慧降級模式。
- **五大學習視圖 (`templates/note.html`)**：
  1. **學習與 AI 摘要測驗**：動態生成核心概念對比表、一鍵生成 3 題小測驗（重按換題）與反白文字詢問內建 AI。
  2. **收藏資料夾檢視**：輕量 SQLite (`storage.py`) 分類儲存筆記與摘要。
  3. **題庫刷題介面**：一鍵加入題庫、互動作答批改與自動累計錯題次數。
  4. **個人化知識圖譜**：SVG 視覺化觀念關聯與間隔重複複習排程。
  5. **⏱️ 考前 5 分鐘速讀模式**：內建 05:00 倒數計時、精簡考點卡與高頻錯題快刷。
- **DevSecOps & HDD 機制**：
  - 伺服器端強制驗證 `X-User-Id`（401）與角色權限 / Feature Toggle 狀態（403）。
  - 內建 W3 Telemetry 實驗追蹤儀表板，統計測驗點擊數、API 延遲（ms）與 ON/OFF 變體對照。

## 🚀 Quick Start (Local / GitHub Codespaces)

```bash
pip install -r requirements.txt
python -m uvicorn main:app --reload
