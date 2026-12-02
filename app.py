import hashlib
import json
from pathlib import Path
from flask import Flask, request, render_template_string

app = Flask(__name__)
FLAGS_PATH = Path(__file__).parent / "flags.json"

PRESET_USERS = [
    "alice", "bob", "charlie", "david", "eve",
    "frank", "grace", "heidi", "ivan", "judy",
]


def load_flags() -> dict:
    """每次請求即時讀取 flags.json，不需重啟伺服器。"""
    default_flags = {
        "new_checkout_enabled": False,
        "rollout_percentage": 0,
        "simulate_bug": False,
    }
    try:
        with FLAGS_PATH.open("r", encoding="utf-8") as f:
            data = json.load(f)
        return {**default_flags, **data}
    except (FileNotFoundError, json.JSONDecodeError) as exc:
        default_flags["_error"] = f"讀取 flags.json 失敗（已自動退回安全預設值）：{exc}"
        return default_flags


def get_user_bucket(user_id: str) -> int:
    """將使用者 ID 以 MD5 雜湊為 0-99 的固定數值，確保同一人每次結果一致。"""
    digest = hashlib.md5(user_id.encode("utf-8")).hexdigest()
    return int(digest, 16) % 100


def should_show_new_checkout(user_id: str, flags: dict) -> tuple[bool, int]:
    """回傳 (是否顯示新版結帳, 使用者雜湊值 0-99)。"""
    bucket = get_user_bucket(user_id)
    if not flags.get("new_checkout_enabled", False):
        return False, bucket
    rollout = int(flags.get("rollout_percentage", 0))
    return bucket < rollout, bucket


HTML_TEMPLATE = """
<!doctype html>
<html lang="zh-Hant">
<head>
  <meta charset="utf-8">
  <title>Feature Flag Demo - 結帳頁面</title>
  <style>
    body {
      font-family: "Microsoft JhengHei", "PingFang TC", sans-serif;
      max-width: 820px;
      margin: 36px auto;
      padding: 0 20px;
      background: #f8fafc;
      color: #1e293b;
      font-size: 20px;
      line-height: 1.6;
    }
    .card {
      background: #ffffff;
      border-radius: 12px;
      padding: 24px 28px;
      margin-bottom: 20px;
      box-shadow: 0 2px 10px rgba(0, 0, 0, 0.08);
    }
    h1 { margin-top: 0; font-size: 30px; }
    h2 { margin-top: 0; font-size: 22px; color: #334155; }
    .badge {
      display: inline-block;
      padding: 4px 12px;
      border-radius: 999px;
      font-weight: bold;
      font-size: 18px;
      color: #fff;
    }
    .badge-on { background: #16a34a; }
    .badge-off { background: #6b7280; }
    .badge-bug { background: #dc2626; }
    .users {
      display: flex;
      flex-wrap: wrap;
      gap: 8px;
      margin: 12px 0 16px;
    }
    .user-pill {
      text-decoration: none;
      padding: 6px 14px;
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
      font-size: 18px;
      padding: 8px 12px;
      border: 2px solid #cbd5e1;
      border-radius: 8px;
      width: 220px;
    }
    .btn {
      display: inline-block;
      font-size: 22px;
      font-weight: bold;
      padding: 14px 28px;
      border: none;
      border-radius: 10px;
      cursor: pointer;
      text-decoration: none;
      color: #ffffff;
    }
    .btn-new { background: #16a34a; }
    .btn-new:hover { background: #15803d; }
    .btn-old { background: #6b7280; }
    .btn-old:hover { background: #4b5563; }
    .btn-secondary {
      font-size: 18px;
      padding: 8px 16px;
      background: #2563eb;
      color: #fff;
      border: none;
      border-radius: 8px;
      cursor: pointer;
      text-decoration: none;
    }
    .alert {
      padding: 16px 20px;
      border-radius: 10px;
      margin-top: 18px;
      font-weight: bold;
    }
    .alert-success { background: #dcfce7; color: #166534; border: 2px solid #16a34a; }
    .alert-old { background: #f3f4f6; color: #374151; border: 2px solid #6b7280; }
    .alert-error { background: #fee2e2; color: #991b1b; border: 2px solid #dc2626; }
    code {
      background: #e2e8f0;
      padding: 2px 6px;
      border-radius: 4px;
      font-size: 18px;
    }
  </style>
</head>
<body>
  <h1>Feature Flag 實作展示：結帳頁面</h1>

  {% if flags.get("_error") %}
    <div class="alert alert-error">{{ flags["_error"] }}</div>
  {% endif %}

  <div class="card">
    <h2>目前 flags.json 設定（不重啟即時生效）</h2>
    <p>
      開關狀態（new_checkout_enabled）：
      <span class="badge {{ 'badge-on' if flags['new_checkout_enabled'] else 'badge-off' }}">
        {{ 'ON（開）' if flags['new_checkout_enabled'] else 'OFF（關）' }}
      </span>
      &nbsp;|&nbsp;
      放量比例（rollout_percentage）：<strong>{{ flags['rollout_percentage'] }}%</strong>
      &nbsp;|&nbsp;
      模擬故障（simulate_bug）：
      <span class="badge {{ 'badge-bug' if flags['simulate_bug'] else 'badge-off' }}">
        {{ 'TRUE（故障中）' if flags['simulate_bug'] else 'FALSE（正常）' }}
      </span>
    </p>
  </div>

  <div class="card">
    <h2>切換使用者（雜湊分流驗證）</h2>
    <div class="users">
      {% for u in preset_users %}
        <a class="user-pill {{ 'active' if u == user_id else '' }}" href="/?user={{ u }}">{{ u }}</a>
      {% endfor %}
    </div>
    <form class="custom-form" method="get" action="/">
      <input type="text" name="user" value="{{ user_id }}" placeholder="輸入任意使用者名稱">
      <button class="btn-secondary" type="submit">切換 / 重新整理</button>
    </form>
    <p style="margin-bottom: 0;">
      目前使用者：<strong>{{ user_id }}</strong>
      ｜ 雜湊值（0-99）：<code>{{ bucket }}</code>
      ｜ 判定條件：<code>{{ bucket }} &lt; {{ flags['rollout_percentage'] }}</code>
      →
      <span class="badge {{ 'badge-on' if is_new else 'badge-off' }}">
        {{ '命中新版' if is_new else '維持舊版' }}
      </span>
    </p>
  </div>

  <div class="card">
    <h2>購物車結帳</h2>
    <p>商品：軟體工程課本 × 1（NT$ 500）</p>

    {% if is_new %}
      <a class="btn btn-new" href="/checkout?user={{ user_id }}">一鍵快速結帳（新版）</a>
    {% else %}
      <a class="btn btn-old" href="/checkout?user={{ user_id }}">傳統結帳流程（舊版）</a>
    {% endif %}

    {% if checkout_result %}
      <div class="alert {{ checkout_result['css'] }}">
        {{ checkout_result['message'] }}
      </div>
    {% endif %}
  </div>
</body>
</html>
"""


@app.route("/")
def index():
    user_id = request.args.get("user", "alice").strip() or "alice"
    flags = load_flags()
    is_new, bucket = should_show_new_checkout(user_id, flags)
    return render_template_string(
        HTML_TEMPLATE,
        flags=flags,
        user_id=user_id,
        bucket=bucket,
        is_new=is_new,
        preset_users=PRESET_USERS,
        checkout_result=None,
    )


@app.route("/checkout")
def checkout():
    user_id = request.args.get("user", "alice").strip() or "alice"
    flags = load_flags()
    is_new, bucket = should_show_new_checkout(user_id, flags)

    if is_new:
        if flags.get("simulate_bug", False):
            result = {
                "css": "alert-error",
                "message": "500 Error：新版結帳模組發生例外錯誤！付款失敗，請立即關閉開關（Kill Switch）！",
            }
        else:
            result = {
                "css": "alert-success",
                "message": f"結帳成功！{user_id} 已透過【新版】一鍵快速結帳完成付款。",
            }
    else:
        result = {
            "css": "alert-old",
            "message": f"結帳成功！{user_id} 已透過【舊版】傳統結帳流程正常完成付款。",
        }

    return render_template_string(
        HTML_TEMPLATE,
        flags=flags,
        user_id=user_id,
        bucket=bucket,
        is_new=is_new,
        preset_users=PRESET_USERS,
        checkout_result=result,
    )


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=True)
