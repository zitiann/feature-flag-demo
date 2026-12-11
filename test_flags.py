import itertools
import math
import unittest

import app as demo_app


def find_minimal_culprits(results: list[tuple[dict, bool]]) -> list[dict]:
    """錯誤開關定位演算法（最小致錯組合搜尋 / Minimal Failing Subsets）。

    輸入:
        results: [(開關設定字典, 是否失敗), ...]
    回傳:
        所有「只要同時成立就一定導致失敗」的最小開關子集合。
    """
    failed = [cfg for cfg, is_fail in results if is_fail]
    passed = [cfg for cfg, is_fail in results if not is_fail]
    if not failed:
        return []

    keys = list(results[0][0].keys())
    minimal_culprits: list[dict] = []

    for r in range(1, len(keys) + 1):
        for key_combo in itertools.combinations(keys, r):
            seen_vals = {tuple(cfg[k] for k in key_combo) for cfg in failed}
            for vals in seen_vals:
                cond = dict(zip(key_combo, vals))
                if any(
                    all(cond.get(ck) == cv for ck, cv in prev.items())
                    for prev in minimal_culprits
                ):
                    continue
                if not any(all(p[k] == v for k, v in cond.items()) for p in passed):
                    minimal_culprits.append(cond)

    return minimal_culprits


class TestStatisticalRollout(unittest.TestCase):
    """對應教授建議：透過依賴注入（DI）驗證大樣本統計分布，並偵測 Statistical Bug。"""

    def test_rollout_30_percent_statistical_convergence(self):
        """注入 rollout_percentage=30，以 N=50,000 與 Z 檢定（99.9% CI, |Z|<3.29）驗證無偏差。"""
        mock_flags = {
            **demo_app.DEFAULT_FLAGS,
            "new_checkout_enabled": True,
            "rollout_percentage": 30,
        }
        sample_size = 50_000
        expected_p = 0.30

        hits = sum(
            1
            for i in range(sample_size)
            if demo_app.evaluate_features(f"user_{i}", mock_flags)["new_checkout"]
        )
        observed_p = hits / sample_size
        std_err = math.sqrt(expected_p * (1 - expected_p) / sample_size)
        z_score = (observed_p - expected_p) / std_err

        print(
            f"\n[統計測試 - 正常實作] N={sample_size}, 命中={hits} ({observed_p:.4%}), "
            f"Z={z_score:+.2f} (門檻 |Z| < 3.29)"
        )
        self.assertLess(abs(z_score), 3.29)

    def test_statistical_test_catches_off_by_one_bug(self):
        """反向驗證：若分流條件誤寫成 <= 30（實際變 31%），Z 檢定可立即偵測出 Statistical Bug。"""
        sample_size = 50_000
        expected_p = 0.30

        buggy_hits = sum(
            1
            for i in range(sample_size)
            if demo_app.get_user_bucket(f"user_{i}") <= 30
        )
        observed_p = buggy_hits / sample_size
        std_err = math.sqrt(expected_p * (1 - expected_p) / sample_size)
        z_score = (observed_p - expected_p) / std_err

        print(
            f"[統計測試 - 模擬 <=30 錯誤] N={sample_size}, 命中={buggy_hits} ({observed_p:.4%}), "
            f"Z={z_score:+.2f} -> 成功抓出 Statistical Bug"
        )
        self.assertGreater(abs(z_score), 3.29)

    def test_small_sample_is_not_always_exact_30_percent(self):
        """驗證小樣本（N=10）確實不一定剛好 30%，但同一使用者重複查詢結果穩定不變。"""
        mock_flags = {
            **demo_app.DEFAULT_FLAGS,
            "new_checkout_enabled": True,
            "rollout_percentage": 30,
        }
        hits_num = sum(
            1
            for i in range(1, 11)
            if demo_app.evaluate_features(f"user{i}", mock_flags)["new_checkout"]
        )
        print(f"[小樣本驗證] user1~user10 實際命中={hits_num}/10（非剛好 30%，屬二項分布正常波動）")
        self.assertEqual(hits_num, 2)

        repeated = [
            demo_app.evaluate_features("alice", mock_flags)["new_checkout"]
            for _ in range(10)
        ]
        self.assertTrue(all(repeated))


class TestCombinatorialFaultLocalization(unittest.TestCase):
    """對應同學提問：透過依賴注入窮舉開關排列組合，並自動定位造成故障的最小開關集合。"""

    def _run_matrix_and_localize(self, evaluator_fn):
        flag_keys = [
            "new_checkout_enabled",
            "simulate_bug",
            "free_shipping_banner_enabled",
            "vip_coupon_enabled",
            "express_pay_enabled",
        ]
        results = []
        for combo in itertools.product([False, True], repeat=len(flag_keys)):
            cfg = dict(zip(flag_keys, combo))
            mock_flags = {
                "new_checkout_enabled": cfg["new_checkout_enabled"],
                "rollout_percentage": 100,
                "simulate_bug": cfg["simulate_bug"],
                "free_shipping_banner_enabled": cfg["free_shipping_banner_enabled"],
                "vip_coupon_users": ["alice"] if cfg["vip_coupon_enabled"] else [],
                "express_pay_rollout_percentage": 100 if cfg["express_pay_enabled"] else 0,
            }
            results.append((cfg, evaluator_fn(mock_flags)))

        return results, find_minimal_culprits(results)

    def test_localize_existing_checkout_bug_via_di(self):
        """測試現有 process_checkout() 全 32 種組合，自動定位出 {'new_checkout_enabled': True, 'simulate_bug': True}。"""
        def check_checkout(mock_flags: dict) -> bool:
            _, _, _, is_error = demo_app.process_checkout(
                user_id="alice",
                requested_pay="express",
                requested_coupon=True,
                flags=mock_flags,
            )
            return is_error

        results, culprits = self._run_matrix_and_localize(check_checkout)
        fail_count = sum(1 for _, is_fail in results if is_fail)
        print(
            f"\n[組合定位 - 現有結帳流程] 共測 {len(results)} 種組合，失敗 {fail_count} 種\n"
            f"  -> 自動定位最小致錯開關：{culprits}"
        )
        self.assertEqual(
            culprits,
            [{"new_checkout_enabled": True, "simulate_bug": True}],
        )

    def test_localize_multi_feature_interaction_conflict(self):
        """模擬多開關互動衝突（免運 + VIP 優惠券 + 快速付款同時開啟時出錯），
        驗證系統能同時精準定位兩個獨立的最小致錯組合。
        """
        def check_with_interaction_bug(mock_flags: dict) -> bool:
            eval_res, _, _, is_error = demo_app.process_checkout(
                user_id="alice",
                requested_pay="express",
                requested_coupon=True,
                flags=mock_flags,
            )
            interaction_bug = (
                eval_res["free_shipping"]
                and eval_res["vip_coupon"]
                and eval_res["express_pay"]
            )
            return is_error or interaction_bug

        results, culprits = self._run_matrix_and_localize(check_with_interaction_bug)
        fail_count = sum(1 for _, is_fail in results if is_fail)
        print(
            f"[組合定位 - 多功能互動衝突] 共測 {len(results)} 種組合，失敗 {fail_count} 種\n"
            f"  -> 自動定位所有最小致錯開關：{culprits}"
        )
        self.assertIn({"new_checkout_enabled": True, "simulate_bug": True}, culprits)
        self.assertIn(
            {
                "free_shipping_banner_enabled": True,
                "vip_coupon_enabled": True,
                "express_pay_enabled": True,
            },
            culprits,
        )


class TestFlaskRouteDependencyInjection(unittest.TestCase):
    """透過 create_app(flags_provider=...) 測試 Flask HTTP 路由，完全不讀寫 flags.json。"""

    def test_http_checkout_blocks_unauthorized_params_with_injected_flags(self):
        mock_flags = {
            **demo_app.DEFAULT_FLAGS,
            "new_checkout_enabled": False,
            "vip_coupon_users": [],
            "express_pay_rollout_percentage": 0,
        }
        test_app = demo_app.create_app(flags_provider=lambda: (mock_flags, []))
        client = test_app.test_client()

        resp = client.get("/checkout?user=alice&pay_method=express&apply_coupon=1")
        html = resp.get_data(as_text=True)
        self.assertEqual(resp.status_code, 200)
        self.assertIn("後端權限阻擋", html)
        self.assertIn("實付 NT$ 560", html)


if __name__ == "__main__":
    unittest.main(verbosity=2)
