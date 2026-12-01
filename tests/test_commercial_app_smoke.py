"""Offline application-level smoke tests. No real credentials or network traffic."""
import os
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch, Mock

from streamlit.testing.v1 import AppTest

APP = str(Path(__file__).resolve().parents[1] / "app" / "ara_pilot_dashboard.py")
FAKE_ENV = {"SUPABASE_URL": "https://supabase.invalid",
            "SUPABASE_PUBLISHABLE_KEY": "sb_publishable_fictional_smoke_test"}

class CommercialAppSmoke(TestCase):
    def run_case(self, roles, mode="operational", click=False, signed=None):
        requests_seen = []
        def fake_request(method, url, **kwargs):
            self.assertTrue(url.startswith(FAKE_ENV["SUPABASE_URL"]))
            path = url.split(FAKE_ENV["SUPABASE_URL"], 1)[1]
            requests_seen.append((path, kwargs.get("json")))
            payload = []
            if path.endswith("/ara_my_access"):
                payload = {"platform_admin": False, "memberships": [{"entity_id": 42, "roles": roles}]}
            elif path.endswith("/ara_my_license"):
                payload = {"state": "evaluation", "access_mode": mode}
            elif path.endswith("/ara_savings_financial_summary"):
                self.assertEqual(kwargs.get("json"), {"p_entity": 42})
                self.assertEqual(kwargs["headers"]["Authorization"], "Bearer fictional-token")
                payload = signed or []
            response = Mock()
            response.ok = True
            response.status_code = 200
            response.json.return_value = payload
            return response

        with patch.dict(os.environ, FAKE_ENV), patch("requests.request", side_effect=fake_request):
            app = AppTest.from_file(APP, default_timeout=30)
            app.session_state["ara_token"] = "fictional-token"
            app.run()
            self.assertFalse(app.exception, [x.message for x in app.exception])
            buttons = [b for b in app.button if b.key == "ara_client_signed_savings_42"]
            if click:
                self.assertEqual(len(buttons), 1)
                buttons[0].click().run()
                self.assertFalse(app.exception, [x.message for x in app.exception])
            else:
                self.assertEqual(len(buttons), 0)
            return app, requests_seen

    def test_compliance_officer_reads_signed_loss(self):
        app, seen = self.run_case(["compliance_officer"], click=True,
                                  signed=[{"measurement_status": "review_accepted_reference_only",
                                           "signed_net_cash_savings": -2100,
                                           "signed_customer_cash_savings_after_fee": -2100,
                                           "simulated_performance_fee": 0,
                                           "net_savings_percent": -21,
                                           "recovered_hours": 500}])
        self.assertIn(("/rest/v1/rpc/ara_savings_financial_summary", {"p_entity": 42}), seen)
        metrics = {m.label: m.value for m in app.metric}
        self.assertEqual(metrics["Net cash savings before fee"], "-$2,100.00")
        self.assertEqual(metrics["Simulated performance fee"], "$0.00")

    def test_evidence_contributor_has_no_summary_control(self):
        _, seen = self.run_case(["evidence_contributor"])
        self.assertFalse(any(p.endswith("/ara_savings_financial_summary") for p, _ in seen))

    def test_blocked_license_has_no_summary_control(self):
        _, seen = self.run_case(["compliance_officer"], mode="blocked")
        self.assertFalse(any(p.endswith("/ara_savings_financial_summary") for p, _ in seen))

    def test_read_only_auditor_can_read_summary(self):
        app, seen = self.run_case(["auditor"], mode="read_only", click=True)
        self.assertIn(("/rest/v1/rpc/ara_savings_financial_summary", {"p_entity": 42}), seen)
        self.assertTrue(any("No financial measurement periods" in x.value for x in app.info))
