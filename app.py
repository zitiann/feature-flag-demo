import hashlib
import json
from pathlib import Path
from typing import Callable
from flask import Flask, redirect, render_template_string, request, url_for

FLAGS_PATH = Path(__file__).parent / "flags.json"

PRESET_USERS = [
    "alice", "bob", "charlie", "david", "eve",
    "frank", "grace", "heidi", "ivan", "judy",
]

BASE_PRICE = 500
SHIPPING_FEE = 60
VIP_DISCOUNT = 50

DEFAULT_FLAGS = {
    "new_checkout_enabled": False,
    "rollout_percentage": 100,
    "simulate_bug": False,
    "free_shipping_banner_enabled": False,
    "vip_coupon_users": [],
    "express_pay_rollout_percentage": 0,
}


def _parse_bool(raw, field_name: str, default: bool, warnings: list[str]) -> bool:
    if isinstance(raw, bool):
        return raw
    warnings.append(f"欄位 {field_name} 必須為布林值（true/false），已退回預設值 {default}。")
    return default


def _parse_percentage(raw, field_name: str, default: int, warnings: list[str]) -> int:
    if isinstance(raw, int) and not isinstance(raw, bool) and 0 <= raw <= 100:
        return raw
    warnings.append(f"欄位 {field_name} 必須為 0–100 的整數，已退回預設值 {default}。")
    return default


def _parse_user_list(raw, field_name: str, warnings: list[str]) -> list[str]:
    if isinstance(raw, list) and all(isinstance(item, str) for item in raw):
        return [item.strip().lower() for item in raw if item.strip()]
    warnings.append(f'欄位 {field_name} 必須為字串陣列（例如 ["bob"]），已退回空清單。')
    return []


def load_flags() -> tuple[dict, list[str]]:
    """每次請求即時讀取並驗證 flags.json，不需重啟伺服器。"""
    warnings: list[str] = []
    if not FLAGS_PATH.exists():
        warnings.append("找不到 flags.json，已自動退回安全預設值。")
        return dict(DEFAULT_FLAGS), warnings

    try:
        with FLAGS_PATH.open("r", encoding="utf-8") as f:
            raw_data = json.load(f)
    except (json.JSONDecodeError, OSError) as exc:
        warnings.append(f"讀取 flags.json 失敗（已自動退回安全預設值）：{exc}")
        return dict(DEFAULT_FLAGS), warnings

    if not isinstance(raw_data, dict):
        warnings.append("flags.json 最外層必須為 JSON 物件（{}），已退回安全預設值。")
        return dict(DEFAULT_FLAGS), warnings

    flags = {
        "new_checkout_enabled": _parse_bool(
            raw_data.get("new_checkout_enabled", DEFAULT_FLAGS["new_checkout_enabled"]),
            "new_checkout_enabled",
            DEFAULT_FLAGS["new_checkout_enabled"],
            warnings,
        ),
        "rollout_percentage": _parse_percentage(
            raw_data.get("rollout_percentage", DEFAULT_FLAGS["rollout_percentage"]),
            "rollout_percentage",
            DEFAULT_FLAGS["rollout_percentage"],
            warnings,
        ),
        "simulate_bug": _parse_bool(
            raw_data.get("simulate_bug", DEFAULT_FLAGS["simulate_bug"]),
            "simulate_bug",
            DEFAULT_FLAGS["simulate_bug"],
            warnings,
        ),
        "free_shipping_banner_enabled": _parse_bool(
            raw_data.get(
                "free_shipping_banner_enabled",
                DEFAULT_FLAGS["free_shipping_banner_enabled"],
            ),
            "free_shipping_banner_enabled",
            DEFAULT_FLAGS["free_shipping_banner_enabled"],
            warnings,
        ),
        "vip_coupon_users": _parse_user_list(
            raw_data.get("vip_coupon_users", DEFAULT_FLAGS["vip_coupon_users"]),
            "vip_coupon_users",
            warnings,
        ),
        "express_pay_rollout_percentage": _parse_percentage(
            raw_data.get(
                "express_pay_rollout_percentage",
                DEFAULT_FLAGS["express_pay_rollout_percentage"],
            ),
            "express_pay_rollout_percentage",
            DEFAULT_FLAGS["express_pay_rollout_percentage"],
            warnings,
        ),
    }
    return flags, warnings


def save_flags(flags: dict) -> None:
    """由管理者後台（/admin）寫回 flags.json。"""
    with FLAGS_PATH.open("w", encoding="utf-8") as f:
        json.dump(flags, f, indent=2, ensure_ascii=False)
        f.write("\n")


def get_user_bucket(user_id: str, feature_salt: str = "") -> int:
    """將使用者 ID 以 MD5 雜湊為 0–99 的固定數值。"""
    raw = f"{feature_salt}:{user_id}" if feature_salt else user_id
    digest = hashlib.md5(raw.encode("utf-8")).hexdigest()
    return int(digest, 16) % 100


def evaluate_features(user_id: str, flags: dict) -> dict:
    """純函式（支援依賴注入）：直接傳入 flags 字典評估所有功能，不依賴實體檔案。"""
    normalized_user = user_id.strip().lower()

    checkout_bucket = get_user_bucket(user_id)
    new_checkout = (
        flags["new_checkout_enabled"]
        and checkout_bucket < flags["rollout_percentage"]
    )
    free_shipping = flags["free_shipping_banner_enabled"]
    vip_coupon = normalized_user in flags["vip_coupon_users"]

    express_pay_bucket = get_user_bucket(user_id, feature_salt="express_pay")
    express_pay = express_pay_bucket < flags["express_pay_rollout_percentage"]

    shipping = 0 if free_shipping else SHIPPING_FEE
    discount = VIP_DISCOUNT if vip_coupon else 0
    total_price = BASE_PRICE + shipping - discount

    return {
        "new_checkout": new_checkout,
        "checkout_bucket": checkout_bucket,
        "free_shipping": free_shipping,
        "vip_coupon": vip_coupon,
        "express_pay": express_pay,
        "express_pay_bucket": express_pay_bucket,
        "shipping": shipping,
        "discount": discount,
        "total_price": total_price,
    }


def process_checkout(
    user_id: str,
    requested_pay: str,
    requested_coupon: bool,
    flags: dict,
) -> tuple[dict, dict, list[str], bool]:
    """純函式（支援依賴注入）：集中處理結帳與後端權限驗證。
    回傳 (eval_res, checkout_result, security_notices, is_error)。
    """
    eval_res = evaluate_features(user_id, flags)

    security_notices: list[str] = []
    actual_pay = "標準付款（信用卡／貨到付款）"
    if requested_pay == "express":
        if eval_res["express_pay"]:
            actual_pay = "快速付款（LINE Pay／Apple Pay）"
        else:
            security_notices.append(
                f"後端權限阻擋：{user_id} 不在快速付款開放名單內，無法自行啟用快速付款，已強制改回標準付款。"
            )

    if requested_coupon and not eval_res["vip_coupon"]:
        security_notices.append(
            f"後端權限阻擋：{user_id} 不符合 VIP 優惠券資格，已忽略非法折扣請求。"
        )

    is_error = False
    if eval_res["new_checkout"]:
        if flags["simulate_bug"]:
            is_error = True
            result = {
                "css": "alert-error",
                "message": "500 Error：新版結帳模組發生例外錯誤！付款失敗，請立即關閉開關（Kill Switch）！",
            }
        else:
            result = {
                "css": "alert-success",
                "message": (
                    f"結帳成功！{user_id} 已透過【新版】一鍵快速結帳完成付款"
                    f"（付款方式：{actual_pay}｜實付 NT$ {eval_res['total_price']}）。"
                ),
            }
    else:
        result = {
            "css": "alert-old",
            "message": (
                f"結帳成功！{user_id} 已透過【舊版】傳統結帳流程正常完成付款"
                f"（付款方式：{actual_pay}｜實付 NT$ {eval_res['total_price']}）。"
            ),
        }

    return eval_res, result, security_notices, is_error


USER_HTML = """
<!doctype html>
<html lang="zh-Hant">
<head>
  <meta charset="utf-8">
  <title>Feature Flag Demo - 一般使用者結帳畫面</title>
  <style>
    body {
      font-family: "Microsoft JhengHei", "PingFang TC", sans-serif;
      max-width: 860px;
      margin: 24px auto;
      padding: 0 20px;
      background: #f8fafc;
      color: #1e293b;
      font-size: 18px;
      line-height: 1.6;
    }
    .topbar {
      display: flex;
      justify-content: space-between;
      align-items: center;
      margin-bottom: 14px;
    }
    .role-tag {
      background: #e2e8f0;
      color: #334155;
      padding: 4px 12px;
      border-radius: 999px;
      font-size: 15px;
      font-weight: bold;
    }
    .admin-link {
      font-size: 15px;
      color: #2563eb;
      text-decoration: none;
      font-weight: bold;
    }
    .card {
      background: #ffffff;
      border-radius: 12px;
      padding: 18px 22px;
      margin-bottom: 16px;
      box-shadow: 0 2px 10px rgba(0, 0, 0, 0.08);
    }
    h1 { margin: 4px 0 0; font-size: 26px; }
    h2 { margin-top: 0; font-size: 20px; color: #334155; }
    .banner-free-ship {
      background: #dbeafe;
      border: 2px solid #2563eb;
      color: #1e40af;
      padding: 12px 18px;
      border-radius: 10px;
      margin-bottom: 16px;
      font-weight: bold;
    }
    .badge {
      display: inline-block;
      padding: 3px 10px;
      border-radius: 999px;
      font-weight: bold;
      font-size: 14px;
      color: #fff;
    }
    .badge-on { background: #16a34a; }
    .badge-off { background: #6b7280; }
    .badge-bug { background: #dc2626; }
    .badge-vip { background: #7c3aed; }
    .users {
      display: flex;
      flex-wrap: wrap;
      gap: 8px;
      margin: 10px 0 12px;
    }
    .user-pill {
      text-decoration: none;
      padding: 5px 12px;
      border-radius: 8px;
      border: 2px solid #cbd5e1;
      color: #1e293b;
      background: #f1f5f9;
      font-weight: bold;
    }
    .user-pill.active {
      border-color: #2563eb;
      background: #dbeafe;
      color: #1d4ed8;
    }
    .custom-form {
      display: flex;
      gap: 10px;
      align-items: center;
    }
    input[type="text"] {
      font-size: 16px;
      padding: 7px 12px;
      border: 2px solid #cbd5e1;
      border-radius: 8px;
      width: 210px;
    }
    .btn {
      display: inline-block;
      font-size: 20px;
      font-weight: bold;
      padding: 12px 24px;
      border: none;
      border-radius: 10px;
      cursor: pointer;
      color: #ffffff;
    }
    .btn-new { background: #16a34a; }
    .btn-old { background: #6b7280; }
    .btn-secondary {
      font-size: 16px;
      padding: 8px 14px;
      background: #2563eb;
      color: #fff;
      border: none;
      border-radius: 8px;
      cursor: pointer;
    }
    .alert {
      padding: 14px 18px;
      border-radius: 10px;
      margin-top: 14px;
      font-weight: bold;
    }
    .alert-success { background: #dcfce7; color: #166534; border: 2px solid #16a34a; }
    .alert-old { background: #f3f4f6; color: #374151; border: 2px solid #6b7280; }
    .alert-error { background: #fee2e2; color: #991b1b; border: 2px solid #dc2626; }
    .alert-warn { background: #fef3c7; color: #92400e; border: 2px solid #f59e0b; }
    table {
      width: 100%;
      border-collapse: collapse;
      font-size: 16px;
    }
    th, td {
      border-bottom: 1px solid #e2e8f0;
      padding: 8px 6px;
      text-align: left;
    }
    code {
      background: #e2e8f0;
      padding: 2px 6px;
      border-radius: 4px;
      font-size: 15px;
    }
    .pay-options {
      margin: 12px 0 14px;
      padding: 12px 14px;
      background: #f8fafc;
      border: 1px solid #cbd5e1;
      border-radius: 8px;
    }
  </style>
</head>
<body>
  <div class="topbar">
    <div>
      <span class="role-tag">一般使用者畫面（僅呈現後端授權功能，無權修改開關）</span>
      <h1>Feature Flag 實作展示：結帳頁面</h1>
    </div>
    <a class="admin-link" href="/admin">管理者／Demo 後台 →</a>
  </div>

  {% for w in warnings %}
    <div class="alert alert-warn">{{ w }}</div>
  {% endfor %}

  {% if eval_res["free_shipping"] %}
    <div class="banner-free-ship">
      免運活動已開啟：本筆訂單享 NT$ 0 運費（原運費 NT$ {{ shipping_fee }}）
    </div>
  {% endif %}

  <div class="card">
    <h2>後端功能判定表（目前使用者：{{ user_id }}）</h2>
    <table>
      <tr>
        <th>功能名稱</th>
        <th>後端判斷依據</th>
        <th>判定結果</th>
      </tr>
      <tr>
        <td>新版結帳流程</td>
        <td>
          總開關 <code>{{ 'ON' if flags['new_checkout_enabled'] else 'OFF' }}</code>
          且 <code>{{ eval_res['checkout_bucket'] }} &lt; {{ flags['rollout_percentage'] }}</code>
          ｜故障模擬：
          <span class="badge {{ 'badge-bug' if flags['simulate_bug'] else 'badge-off' }}">
            {{ 'TRUE（故障中）' if flags['simulate_bug'] else 'FALSE' }}
          </span>
        </td>
        <td>
          <span class="badge {{ 'badge-on' if eval_res['new_checkout'] else 'badge-off' }}">
            {{ '新版（開）' if eval_res['new_checkout'] else '舊版（關）' }}
          </span>
        </td>
      </tr>
      <tr>
        <td>免運提示橫幅</td>
        <td>全域獨立開關 <code>free_shipping_banner_enabled</code></td>
        <td>
          <span class="badge {{ 'badge-on' if eval_res['free_shipping'] else 'badge-off' }}">
            {{ '開啟' if eval_res['free_shipping'] else '關閉' }}
          </span>
        </td>
      </tr>
      <tr>
        <td>VIP 專屬優惠券（折 NT$ {{ vip_discount }}）</td>
        <td>使用者是否在 <code>vip_coupon_users</code> 白名單內</td>
        <td>
          <span class="badge {{ 'badge-vip' if eval_res['vip_coupon'] else 'badge-off' }}">
            {{ '符合資格' if eval_res['vip_coupon'] else '未授權' }}
          </span>
        </td>
      </tr>
      <tr>
        <td>快速付款（LINE Pay / Apple Pay）</td>
        <td>獨立雜湊 <code>{{ eval_res['express_pay_bucket'] }} &lt; {{ flags['express_pay_rollout_percentage'] }}</code></td>
        <td>
          <span class="badge {{ 'badge-on' if eval_res['express_pay'] else 'badge-off' }}">
            {{ '已開啟' if eval_res['express_pay'] else '未開啟' }}
          </span>
        </td>
      </tr>
    </table>
  </div>

  <div class="card">
    <h2>切換使用者</h2>
    <div class="users">
      {% for u in preset_users %}
        <a class="user-pill {{ 'active' if u == user_id else '' }}" href="/?user={{ u }}">{{ u }}</a>
      {% endfor %}
    </div>
    <form class="custom-form" method="get" action="/">
      <input type="text" name="user" value="{{ user_id }}" placeholder="輸入任意使用者名稱">
      <button class="btn-secondary" type="submit">切換 / 重新整理</button>
    </form>
  </div>

  <div class="card">
    <h2>購物車結帳</h2>
    <p>
      商品：軟體工程課本 × 1（NT$ {{ base_price }}）<br>
      運費：NT$ {{ eval_res["shipping"] }}
      {% if eval_res["free_shipping"] %}<strong>（已套用免運）</strong>{% endif %}<br>
      {% if eval_res["vip_coupon"] %}
        VIP 優惠券折扣：<strong>- NT$ {{ eval_res["discount"] }}</strong><br>
      {% endif %}
      <strong>應付總額：NT$ {{ eval_res["total_price"] }}</strong>
    </p>

    <form method="get" action="/checkout">
      <input type="hidden" name="user" value="{{ user_id }}">

      <div class="pay-options">
        <strong>選擇付款方式：</strong><br>
        <label>
          <input type="radio" name="pay_method" value="standard" checked>
          信用卡 / 貨到付款（標準付款）
        </label><br>
        {% if eval_res["express_pay"] %}
          <label>
            <input type="radio" name="pay_method" value="express">
            LINE Pay / Apple Pay（快速付款 — 後端已為您開啟）
          </label>
        {% else %}
          <span style="color:#64748b; font-size:15px;">
            （快速付款目前未對 {{ user_id }} 開放，故不顯示此選項）
          </span>
        {% endif %}
      </div>

      {% if eval_res["vip_coupon"] %}
        <p style="margin-top:0;">
          <label>
            <input type="checkbox" name="apply_coupon" value="1" checked>
            套用 VIP 專屬優惠券（折抵 NT$ {{ vip_discount }}）
          </label>
        </p>
      {% endif %}

      {% if eval_res["new_checkout"] %}
        <button class="btn btn-new" type="submit">一鍵快速結帳（新版）</button>
      {% else %}
        <button class="btn btn-old" type="submit">傳統結帳流程（舊版）</button>
      {% endif %}
    </form>

    {% for notice in security_notices %}
      <div class="alert alert-warn">{{ notice }}</div>
    {% endfor %}

    {% if checkout_result %}
      <div class="alert {{ checkout_result['css'] }}">
        {{ checkout_result['message'] }}
      </div>
    {% endif %}
  </div>
</body>
</html>
"""

ADMIN_HTML = """
<!doctype html>
<html lang="zh-Hant">
<head>
  <meta charset="utf-8">
  <title>管理者／Demo 控制後台 - flags.json</title>
  <style>
    body {
      font-family: "Microsoft JhengHei", "PingFang TC", sans-serif;
      max-width: 780px;
      margin: 28px auto;
      padding: 0 20px;
      background: #0f172a;
      color: #f8fafc;
      font-size: 18px;
      line-height: 1.6;
    }
    .card {
      background: #1e293b;
      border-radius: 12px;
      padding: 22px 26px;
      border: 1px solid #334155;
    }
    h1 { margin-top: 0; font-size: 26px; color: #38bdf8; }
    label { display: block; margin: 12px 0 6px; font-weight: bold; }
    input[type="number"], input[type="text"] {
      font-size: 17px;
      padding: 8px 12px;
      border-radius: 8px;
      border: 1px solid #475569;
      background: #0f172a;
      color: #f8fafc;
      width: 100%;
      box-sizing: border-box;
    }
    .hint { font-size: 14px; color: #94a3b8; margin-top: 2px; }
    .btn-save {
      margin-top: 18px;
      font-size: 18px;
      font-weight: bold;
      padding: 12px 24px;
      background: #16a34a;
      color: #fff;
      border: none;
      border-radius: 8px;
      cursor: pointer;
    }
    .back-link { color: #38bdf8; text-decoration: none; font-weight: bold; }
    .msg-ok { background: #14532d; border: 1px solid #22c55e; padding: 12px; border-radius: 8px; margin-bottom: 14px; }
    .msg-err { background: #7f1d1d; border: 1px solid #ef4444; padding: 12px; border-radius: 8px; margin-bottom: 14px; }
  </style>
</head>
<body>
  <p><a class="back-link" href="/">← 返回一般使用者結帳畫面</a></p>
  <div class="card">
    <h1>管理者／Demo 控制後台（寫入 flags.json）</h1>
    <p class="hint">
      此頁面僅供管理者或課堂 Demo 操作者調整後端開關；直接編輯本機 flags.json 檔案亦可達相同效果。
    </p>

    {% if saved %}
      <div class="msg-ok">已寫入 flags.json，一般使用者重新整理頁面即生效（不需重啟伺服器）。</div>
    {% endif %}
    {% if error_msg %}
      <div class="msg-err">{{ error_msg }}</div>
    {% endif %}

    <form method="post" action="/admin">
      <label>
        <input type="checkbox" name="new_checkout_enabled" {{ 'checked' if flags['new_checkout_enabled'] else '' }}>
        new_checkout_enabled（新版結帳總開關 / Kill Switch）
      </label>

      <label for="rollout_percentage">rollout_percentage（新版結帳放量比例 0–100%）</label>
      <input id="rollout_percentage" type="number" name="rollout_percentage" min="0" max="100" value="{{ flags['rollout_percentage'] }}">

      <label>
        <input type="checkbox" name="simulate_bug" {{ 'checked' if flags['simulate_bug'] else '' }}>
        simulate_bug（模擬新版結帳 500 故障）
      </label>

      <hr style="border-color:#334155; margin:20px 0;">

      <label>
        <input type="checkbox" name="free_shipping_banner_enabled" {{ 'checked' if flags['free_shipping_banner_enabled'] else '' }}>
        free_shipping_banner_enabled（獨立開關：免運提示橫幅與免運折抵）
      </label>

      <label for="vip_coupon_users">vip_coupon_users（白名單：以逗號分隔使用者名稱，例如 bob, charlie）</label>
      <input id="vip_coupon_users" type="text" name="vip_coupon_users" value="{{ flags['vip_coupon_users'] | join(', ') }}">
      <div class="hint">留空代表目前無人擁有 VIP 優惠券資格。</div>

      <label for="express_pay_rollout_percentage">express_pay_rollout_percentage（獨立分流：快速付款開放比例 0–100%）</label>
      <input id="express_pay_rollout_percentage" type="number" name="express_pay_rollout_percentage" min="0" max="100" value="{{ flags['express_pay_rollout_percentage'] }}">

      <button class="btn-save" type="submit">儲存並即時生效</button>
    </form>
  </div>
</body>
</html>
"""


def create_app(
    flags_provider: Callable[[], tuple[dict, list[str]]] = load_flags,
    flags_saver: Callable[[dict], None] = save_flags,
) -> Flask:
    """App Factory（依賴注入介面）：
    - 預設執行：讀取與寫入本機 flags.json，行為與先前版本完全一致。
    - 自動化測試：可注入自訂 flags_provider（回傳模擬字典），測試過程完全不碰實體檔案。
    """
    flask_app = Flask(__name__)

    @flask_app.route("/")
    def index():
        user_id = request.args.get("user", "alice").strip() or "alice"
        flags, warnings = flags_provider()
        eval_res = evaluate_features(user_id, flags)
        return render_template_string(
            USER_HTML,
            flags=flags,
            warnings=warnings,
            user_id=user_id,
            eval_res=eval_res,
            preset_users=PRESET_USERS,
            base_price=BASE_PRICE,
            shipping_fee=SHIPPING_FEE,
            vip_discount=VIP_DISCOUNT,
            checkout_result=None,
            security_notices=[],
        )

    @flask_app.route("/checkout")
    def checkout():
        user_id = request.args.get("user", "alice").strip() or "alice"
        requested_pay = request.args.get("pay_method", "standard").strip()
        requested_coupon = request.args.get("apply_coupon") == "1"

        flags, warnings = flags_provider()
        eval_res, result, security_notices, _ = process_checkout(
            user_id, requested_pay, requested_coupon, flags
        )
        return render_template_string(
            USER_HTML,
            flags=flags,
            warnings=warnings,
            user_id=user_id,
            eval_res=eval_res,
            preset_users=PRESET_USERS,
            base_price=BASE_PRICE,
            shipping_fee=SHIPPING_FEE,
            vip_discount=VIP_DISCOUNT,
            checkout_result=result,
            security_notices=security_notices,
        )

    @flask_app.route("/admin", methods=["GET", "POST"])
    def admin():
        flags, warnings = flags_provider()
        error_msg = "；".join(warnings) if warnings else None

        if request.method == "POST":
            try:
                rollout_pct = int(request.form.get("rollout_percentage", "0"))
                express_pct = int(request.form.get("express_pay_rollout_percentage", "0"))
                if not (0 <= rollout_pct <= 100) or not (0 <= express_pct <= 100):
                    raise ValueError("比例必須介於 0 到 100 之間。")
            except ValueError as exc:
                return render_template_string(
                    ADMIN_HTML, flags=flags, saved=False, error_msg=f"輸入格式錯誤：{exc}"
                )

            raw_users = request.form.get("vip_coupon_users", "")
            vip_users = [u.strip().lower() for u in raw_users.split(",") if u.strip()]

            updated_flags = {
                "new_checkout_enabled": "new_checkout_enabled" in request.form,
                "rollout_percentage": rollout_pct,
                "simulate_bug": "simulate_bug" in request.form,
                "free_shipping_banner_enabled": "free_shipping_banner_enabled" in request.form,
                "vip_coupon_users": vip_users,
                "express_pay_rollout_percentage": express_pct,
            }
            flags_saver(updated_flags)
            return redirect(url_for("admin", saved="1"))

        saved = request.args.get("saved") == "1"
        return render_template_string(
            ADMIN_HTML, flags=flags, saved=saved, error_msg=error_msg
        )

    return flask_app


app = create_app()

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=True)
