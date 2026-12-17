# Gate.io Vegas Tunnel Scanner

以已收盤的 Gate.io 現貨 1H K 線掃描 USDT 交易對，依 Vegas Tunnel 突破/跌破條件排序，並可將結果送到 Telegram。

## 本地執行

需求：Python 3.11 或更新版本。

```bash
python -m pip install -r requirements.txt
cp .env.example .env
# 編輯 .env 填入 Telegram Bot Token 與 Chat ID
python main.py
```

不設定 Telegram 憑證也能只掃描並在終端機檢視結果：

```bash
python main.py --dry-run
```

主要環境變數：

| 變數 | 預設值 | 說明 |
| --- | --- | --- |
| `MIN_QUOTE_VOLUME_USDT` | `100000` | 24 小時 USDT 成交額下限 |
| `TOP_N` | `10` | 每個方向最多通知數量 |
| `TELEGRAM_BOT_TOKEN` | 無 | Telegram Bot API Token；正式推播必填 |
| `TELEGRAM_CHAT_ID` | 無 | Telegram 對話/群組 ID；正式推播必填 |

訊號只使用已收盤 K 線。若 API 未提供 K 線收盤旗標，程式會按 K 線時間戳與週期排除未收盤資料。EMA 576/676 以 1H 資料計算，對應 4H EMA 144/169。

## 掃描與訊號邏輯

- 先篩選 24 小時成交額達門檻的 `_USDT` 現貨交易對，並排除常見穩定幣與槓桿代幣。
- 使用 1H EMA 12、144/169 隧道及 576/676 大週期濾網；只辨識剛突破/跌破隧道且乖離率介於 0.1%–5% 的訊號。
- 每個方向分別依大週期共振、成交量比及隧道寬度評分，最多列出 `TOP_N` 個結果。
- 掃描以非同步請求執行，並限制並發與請求頻率；遇到限流或伺服器錯誤會有限次退避重試。

## GitHub Actions 部署

在 repository 的 **Settings → Secrets and variables → Actions** 建立 `TELEGRAM_BOT_TOKEN` 與 `TELEGRAM_CHAT_ID`。推送後，工作流程會於 UTC 每 4 小時的第 2 分鐘執行，也可在 Actions 頁面手動執行。

先對 Bot 傳送 `/start`，並確認 Chat ID 正確。未提供 Secrets 時，正式工作流程會明確失敗，不會假裝推播成功。

## 驗證

```bash
python -m unittest discover -s tests -v
```

策略與參數定義詳見 [gate_io_telegram.md](gate_io_telegram.md)。
