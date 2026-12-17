# Gate.io 維加斯通道自動掃描與 Telegram 推播機器人 - 開發藍圖計畫書

> **文件目標**：本藍圖提供完整、可直接落地的技術規格與施工步驟。將本文件放入 GitHub Codespaces 後，開發者或 AI 輔助工具可嚴格按照本藍圖建立專案、完成開發、進行本地驗證，並透過 GitHub Actions 實現每 4 小時自動全自動掃描與推播。

---

## 1. 系統架構與核心目標

### 1.1 專案目標
* **全自動排程**：利用免費的 **GitHub Actions** 每 4 小時（配合 4H/1H K 線收盤後）自動觸發執行。
* **全市場掃描**：撈取 Gate.io 現貨市場（Spot）中所有 `*_USDT` 交易對，經流動性初篩後掃描符合維加斯通道的標的。
* **精準訊號過濾**：依據經典維加斯通道理論（Vegas Tunnel Method），結合多週期濾網與 EMA 12 動能確認，篩選出**「正要起漲（Top 10）」**與**「正要起跌（Top 10）」**的代幣。
* **即時推播**：透過 **Telegram Bot API** 將結果格式化推送至指定手機群組或個人對話框。

### 1.2 技術棧（Tech Stack）
* **語言**：Python 3.11+
* **非同步網路請求**：`aiohttp` + `asyncio`（用於高併發抓取數百至上千檔 K 線，並搭配 Semaphore 控管速率限制）
* **資料處理與指標計算**：`pandas` + `numpy`（避免依賴難編譯的 TA-Lib，確保 GitHub Actions 環境秒裝秒跑）
* **排程與部署**：GitHub Actions (`.github/workflows/vegas_scanner.yml`)
* **通知管道**：Telegram Bot API (`POST https://api.telegram.org/bot<TOKEN>/sendMessage`)

---

## 2. 專案目錄結構

請在專案根目錄建立以下結構：

```text
gateio-vegas-scanner/
├── .github/
│   └── workflows/
│       └── vegas_scanner.yml      # GitHub Actions 每 4 小時排程設定
├── src/
│   ├── __init__.py
│   ├── config.py                  # 環境變數與策略參數設定
│   ├── gateio_client.py           # Gate.io API v4 非同步客戶端 (含限速與重試)
│   ├── indicators.py              # 維加斯通道指標與訊號評分邏輯
│   └── notifier.py                # Telegram 訊息格式化與發送模組
├── main.py                        # 主程式入口 (串接抓取、分析、排序、推播)
├── requirements.txt               # Python 依賴套件清單
├── .env.example                   # 本地測試環境變數範本
└── .gitignore                     # 排除 .env, __pycache__ 等
```

---

## 3. Gate.io API v4 串接規格

### 3.1 Base URL 與公開端點（免 API Key）
本專案僅讀取公開行情，**不需要**申請 Gate.io API Key。
* **Base URL**：`https://api.gateio.ws/api/v4`

#### 步驟 A：取得所有交易對與 24h 成交額（用於流動性初篩）
* **端點**：`GET /spot/tickers`
* **說明**：一次請求即可拿回 Gate.io 所有現貨交易對（2,000+ 檔）的即時價格、24h 漲跌幅與 24h 成交額。
* **回傳關鍵欄位**：
  * `currency_pair`: 交易對名稱（例如 `"BTC_USDT"`）
  * `last`: 最新成交價
  * `quote_volume`: 24 小時成交額（以 USDT 計價）
* **過濾規則（強烈建議，大幅減少無效請求與假訊號）**：
  1. 僅保留以 `_USDT` 結尾的現貨交易對。
  2. 排除穩定幣對（如 `USDC_USDT`, `FDUSD_USDT`, `DAI_USDT`, `TUSD_USDT`, `USDE_USDT`）及槓桿代幣（檔名含 `3L`, `3S`, `5L`, `5S`）。
  3. 流動性門檻：`float(quote_volume) >= MIN_QUOTE_VOLUME_USDT`（預設建議 `100000`，即 24h 成交額大於 10 萬 USDT，可有效過濾掉 2,000 多檔中沒有深度、極易插針的死幣；若仍想全掃，可將此門檻調低至 `0`）。

#### 步驟 B：批量抓取 K 線資料
* **端點**：`GET /spot/candlesticks`
* **查詢參數**：
  * `currency_pair`: 例如 `BTC_USDT`
  * `interval`: 預設 `1h`（符合維加斯通道原始 1 小時圖設定）
  * `limit`: `1000`（Gate.io 單次上限為 1000 根，足夠讓 `EMA 676` 完成收斂計算）
* **回傳格式**（二維陣列，每個元素依序為字串）：
  `[timestamp, quote_volume, close, high, low, open, base_volume, is_closed]`
* **防未來函數（CRITICAL）**：
  * 務必檢查最後一根 K 線的 `is_closed`（或直接剔除最後一根尚未收盤的 K 線，以**倒數第二根已收盤 K 線**作為訊號判斷基準），避免盤中假突破與插針。

### 3.2 速率限制與並發控制（Rate Limiting）
* Gate.io 公開 REST API 具有 IP 頻率限制（約每 10 秒 100~300 次請求不等）。
* **工程設計要求**：
  * 使用 `asyncio.Semaphore(15)` 限制同時並發數。
  * 在請求間加入微小延遲或批次處理，並在遇到 HTTP `429 Too Many Requests` 或 `5xx` 時實作**指數退避重試（Exponential Backoff）**，最多重試 3 次。
  * 預估 400~800 檔有流動性的幣種，可在 1~2 分鐘內穩定掃描完畢，不會觸發 GitHub Actions 的逾時限制。

---

## 4. 維加斯通道（Vegas Tunnel）量化策略與評分邏輯

### 4.1 指標參數
全部基於已收盤 K 線的 `close` 價格，使用 `pandas.Series.ewm(span=N, adjust=False).mean()` 計算：
* **濾網線**：`EMA_12`
* **主隧道（1H 維加斯通道）**：
  * `EMA_144`、`EMA_169`
  * 定義隧道上緣：`Tunnel_High = max(EMA_144, EMA_169)`
  * 定義隧道下緣：`Tunnel_Low = min(EMA_144, EMA_169)`
  * 定義隧道中軸：`Tunnel_Mid = (EMA_144 + EMA_169) / 2`
* **大週期趨勢隧道（4H 等效濾網）**：
  * `EMA_576`、`EMA_676`
  * 定義大隧道上緣：`Macro_High = max(EMA_576, EMA_676)`
  * 定義大隧道下緣：`Macro_Low = min(EMA_576, EMA_676)`

### 4.2 訊號定義（「正要起漲」與「正要起跌」）

定義 `t` 為最新已收盤 K 線索引，`t-1` 為前一根已收盤 K 線索引。

#### 🟢 正要起漲（Bullish Breakout）條件
1. **突破隧道（剛起漲）**：
   * 前一根收盤價仍在隧道內或下方：`close[t-1] <= Tunnel_High[t-1]`（或近 3 根內有回踩/穿越紀錄）。
   * 最新收盤價站穩隧道上方：`close[t] > Tunnel_High[t]`。
2. **短線動能確認（EMA 12 濾網）**：
   * `EMA_12[t] > Tunnel_High[t]`（或 `EMA_12[t] > EMA_12[t-1]` 且 `close[t] > EMA_12[t]`），確認動能跟上而非單根插針。
3. **乖離率保護（避免追高）**：
   * 距離隧道上緣的乖離率 `dist_pct = (close[t] - Tunnel_High[t]) / Tunnel_High[t]` 需介於 `0.1% ~ 5.0%` 之間（確保是「正要」起漲，而不是已經漲了 30%）。
4. **加分項（大週期順勢）**：
   * 若 `Tunnel_Low[t] > Macro_High[t]`，代表 1H 與 4H 同為多頭排列，標記為 `🔥 雙週期共振` 並提高排序分數。

#### 🔴 正要起跌（Bearish Breakdown）條件
1. **跌破隧道（剛起跌）**：
   * 前一根收盤價仍在隧道內或上方：`close[t-1] >= Tunnel_Low[t-1]`。
   * 最新收盤價跌破隧道下方：`close[t] < Tunnel_Low[t]`。
2. **短線動能確認（EMA 12 濾網）**：
   * `EMA_12[t] < Tunnel_Low[t]`（或 `EMA_12[t] < EMA_12[t-1]` 且 `close[t] < EMA_12[t]`）。
3. **乖離率保護（避免追空）**：
   * 距離隧道下緣的乖離率 `dist_pct = (Tunnel_Low[t] - close[t]) / Tunnel_Low[t]` 需介於 `0.1% ~ 5.0%` 之間。
4. **加分項（大週期順勢）**：
   * 若 `Tunnel_High[t] < Macro_Low[t]`，代表 1H 與 4H 同為空頭排列，標記為 `❄️ 雙週期共振` 並提高排序分數。

### 4.3 Top 10 排序演算法（Score）
當符合條件的幣種超過 10 檔時，依據綜合分數由高至低取前 10 名：
$$\text{Score} = w_1 \cdot \text{Macro\_Align} + w_2 \cdot \text{Volume\_Ratio} + w_3 \cdot \text{Tunnel\_Tightness}$$
* `Macro_Align`：大週期（EMA 576/676）同向共振給予高權重（例如 `+50` 分）。
* `Volume_Ratio`：突破當根成交量 / 近 20 根平均成交量（放量突破優先，上限截斷避免極端值）。
* `Tunnel_Tightness`：`(Tunnel_High - Tunnel_Low) / Tunnel_Mid` 越小（均線黏合後剛發散）分數越高。

*(註：若當次掃描符合嚴格條件的數量不足 10 檔，則依分數回傳實際符合的檔數，並在訊息中註明。)*

---

## 5. Telegram 通知格式設計

### 5.1 前置設定（使用者操作）
1. 在 Telegram 搜尋 `@BotFather`，發送 `/newbot` 建立機器人，取得 `TELEGRAM_BOT_TOKEN`。
2. 搜尋 `@userinfobot` 或 `@RawDataBot` 取得自己的 `TELEGRAM_CHAT_ID`。
3. 先對自己剛建立的機器人發送一句 `/start`（否則機器人無法主動私訊你）。

### 5.2 推播訊息範本（HTML 或 MarkdownV2 格式）
```text
📊 【Gate.io 維加斯通道掃描報告】
🕒 掃描時間：2026-12-17 12:00 (UTC+8)
🔍 掃描標的：612 檔 USDT 交易對 (1H 收盤確認)

🟢 正要起漲 Top 10
1. BTC_USDT | 現價: 98,420 | 距通道: +0.6% | 🔥共振 | 量比: 2.1x
2. SOL_USDT | 現價: 215.4 | 距通道: +1.1% | 🔥共振 | 量比: 1.8x
...

🔴 正要起跌 Top 10
1. XYZ_USDT | 現價: 0.452 | 距通道: -0.8% | ❄️共振 | 量比: 2.4x
...

⚠️ 免責聲明：本訊息為量化指標自動篩選結果，不構成任何投資建議。
```

---

## 6. GitHub Actions 自動化排程設定

檔案路徑：`.github/workflows/vegas_scanner.yml`

```yaml
name: Gate.io Vegas Tunnel Scanner

on:
  schedule:
    # 每 4 小時的整點後第 2 分鐘執行 (確保 1H/4H K 線已完全收盤)
    - cron: '2 */4 * * *'
  workflow_dispatch: # 支援手動點擊立即測試

jobs:
  scan-and-notify:
    runs-on: ubuntu-latest
    timeout-minutes: 15

    steps:
      - name: Checkout repository
        uses: actions/checkout@v4

      - name: Set up Python
        uses: actions/setup-python@v5
        with:
          python-version: '3.11'
          cache: 'pip'

      - name: Install dependencies
        run: |
          python -m pip install --upgrade pip
          pip install -r requirements.txt

      - name: Run Vegas Scanner
        env:
          TELEGRAM_BOT_TOKEN: ${{ secrets.TELEGRAM_BOT_TOKEN }}
          TELEGRAM_CHAT_ID: ${{ secrets.TELEGRAM_CHAT_ID }}
          MIN_QUOTE_VOLUME_USDT: "100000"
          TOP_N: "10"
        run: python main.py
```

### GitHub Secrets 設定步驟
前往 GitHub Repo 的 **Settings → Secrets and variables → Actions → New repository secret**，新增：
1. `TELEGRAM_BOT_TOKEN`
2. `TELEGRAM_CHAT_ID`

---

## 7. `requirements.txt` 清單

```text
aiohttp>=3.9.0
pandas>=2.1.0
numpy>=1.26.0
python-dotenv>=1.0.0
```

---

## 8. Codespaces 按圖施工步驟（Checklist）

1. **建立檔案**：依照第 2 節目錄結構建立所有空檔案與 `requirements.txt`。
2. **實作 `src/config.py`**：讀取環境變數與策略預設參數（`EMA` 週期、最小成交額、`TOP_N`）。
3. **實作 `src/gateio_client.py`**：使用 `aiohttp` 實作 `get_usdt_pairs()` 與 `get_candlesticks(pair, interval='1h', limit=1000)`，內建 `Semaphore` 與 `429` 重試機制。
4. **實作 `src/indicators.py`**：實作 EMA 12 / 144 / 169 / 576 / 676 計算、突破/跌破判斷、乖離率保護與綜合評分排序。
5. **實作 `src/notifier.py`**：格式化訊息並以非同步或 `requests`/`aiohttp` 發送至 Telegram Bot API（注意 Telegram 單則訊息長度上限為 4096 字元，必要時分段發送）。
6. **實作 `main.py`**：串接完整流程並加上詳細的 `logging`（印出初篩檔數、成功抓取數、失敗數、起漲/起跌符合數與總耗時）。
7. **本地驗證**：
   * 在 Codespaces 終端機執行 `pip install -r requirements.txt`。
   * 設定 `.env` 填入測試用 Token 與 Chat ID。
   * 執行 `python main.py`，確認手機順利收到 Telegram 推播。
8. **上線部署**：Push 至 GitHub 並設定好 Secrets，於 **Actions** 頁面手動點擊 **Run workflow** 進行首次雲端測試，通過後即每 4 小時全自動運行。