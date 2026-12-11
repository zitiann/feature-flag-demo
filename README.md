# Feature Flag 與漸進式發布 — 課堂 Demo 操作手冊（主講人用）

本專案使用 Python Flask 與 `flags.json` 示範「部署 ≠ 發布」，全程不重啟伺服器即可即時控制功能。

## 一、環境安裝與啟動（上台前 5 分鐘完成）

在 Windows PowerShell 依序執行以下指令：

```powershell
git clone [https://github.com/](https://github.com/)zitiann/feature-flag-demo.git
cd feature-flag-demo
git checkout feature/multi-flags
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python app.py
```

* 若 PowerShell 阻擋啟動指令，改開一般命令提示字元（CMD）執行 `.venv\Scripts\activate.bat`。
* 看到 `Running on http://127.0.0.1:5000` 即啟動成功，**Demo 期間請勿關閉此視窗**。

## 二、上台前視窗排版與重置

1. **左右分割螢幕**：
   * **左半邊**：開啟 VS Code 顯示 `flags.json`（字體放大至 20pt 以上），或開啟瀏覽器分頁 `http://127.0.0.1:5000/admin`。
   * **右半邊**：開啟瀏覽器顯示 `http://127.0.0.1:5000/?user=alice`（縮放調整為 125%–150%，確保能同時看到判定表與下方結帳按鈕）。
2. **確認初始設定**：確定 `flags.json` 為以下初始值（全部關閉），按 `F5` 確認按鈕為灰色「傳統結帳流程（舊版）」：

```json
{
  "new_checkout_enabled": false,
  "rollout_percentage": 100,
  "simulate_bug": false,
  "free_shipping_banner_enabled": false,
  "vip_coupon_users": [],
  "express_pay_rollout_percentage": 0
}
```

## 三、現場 3.5 分鐘操作腳本

### 第一幕：獨立開關即時生效（約 45 秒）
* **操作**：將 `free_shipping_banner_enabled` 改為 `true` 後按 `Ctrl + S` 存檔，右側瀏覽器按 `F5`。
* **重點**：頂部出現藍色免運橫幅（總額從 NT$ 560 降至 NT$ 500），但結帳按鈕仍是灰色舊版。強調「免運」與「新版結帳」各自獨立，且全程不重啟伺服器。

### 第二幕：30% 漸進式發布、白名單與後端防篡改（約 1 分 30 秒）
* **操作**：將 `flags.json` 改為以下設定並存檔，右側瀏覽器按 `F5`：
  ```json
  {
    "new_checkout_enabled": true,
    "rollout_percentage": 30,
    "simulate_bug": false,
    "free_shipping_banner_enabled": true,
    "vip_coupon_users": ["bob", "charlie"],
    "express_pay_rollout_percentage": 50
  }
  ```
* **依序點擊帳號驗證**：
  1. 點 **`alice`**：雜湊值 `0`（< 30），看到**綠色新版結帳** + **快速付款**，但無 VIP 優惠券；連續按 2 次 `F5`，強調結果固定不跳動。
  2. 點 **`bob`**：雜湊值 `32`（>= 30），維持**灰色舊版結帳**，但因為在白名單內所以有 **VIP 優惠券（折 NT$ 50）** + **快速付款**。
  3. 點 **`judy`**：雜湊值 `7`（< 30），有**綠色新版結帳**，但沒有快速付款與 VIP 優惠券。
  4. **驗證後端權限阻擋**：在網址列貼上並前往 `http://127.0.0.1:5000/checkout?user=judy&pay_method=express&apply_coupon=1`，畫面跳出兩條黃色「後端權限阻擋」警告，證明使用者無法自行繞過後端開啟功能。

### 第三幕：Kill Switch 緊急回復（約 1 分 15 秒）
* **觸發故障**：將 `simulate_bug` 改為 `true` 存檔 → 點回 **`alice`** → 按下綠色「一鍵快速結帳（新版）」→ 畫面出現紅色 `500 Error` 錯誤。
* **秒速回復**：保持 `simulate_bug` 為 `true` 不動，將 `new_checkout_enabled` 改回 `false` 存檔 → 在瀏覽器直接按 `F5`。
* **重點**：指著紅色的 `TRUE（故障中）` 與下方的「舊版結帳成功」，強調「新版 Bug 還沒修好、也沒重新部署，關掉開關就能立刻恢復服務，且免運活動不受影響」。

## 四、緊急狀況處理

* **按 `F5` 畫面沒變**：確認 `flags.json` 已按 `Ctrl + S` 存檔（檔名旁沒有未存檔圓點）。
* **畫面出現黃色 JSON 錯誤提示**：檢查 `flags.json` 是否漏掉逗號或引號；程式已自動退回安全預設值，不會當機。
* **現場環境完全異常**：直接切換播放事先錄製好的備用影片。

## 五、自動化測試驗證（依賴注入）

確認已啟動虛擬環境（`.venv`）後，在專案目錄執行以下指令：

```powershell
python -m unittest test_flags.py -v
```

此測試透過依賴注入（Dependency Injection）傳入模擬的 `flags` 字典（不讀寫實體 `flags.json`），一次驗證 6 項測試：大樣本（N=50,000）統計分布 Z 檢定、模擬誤寫邊界的 Statistical Bug 偵測、32 種開關組合錯誤自動定位，以及 Flask HTTP 路由權限阻擋。
