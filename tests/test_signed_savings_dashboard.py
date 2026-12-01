"""Offline tests for the signed savings dashboard; no credentials or network."""
import ast
from contextlib import nullcontext
from decimal import Decimal, InvalidOperation
from pathlib import Path
import unittest

SOURCE = Path(__file__).resolve().parents[1] / "app" / "ara_pilot_dashboard.py"

class FakeStreamlit:
    def __init__(self):
        self.metrics = {}
        self.messages = []
    def metric(self, label, value):
        self.metrics[label] = value
    def container(self, **kwargs):
        return nullcontext()
    def __getattr__(self, name):
        return lambda message: self.messages.append(str(message))

class SignedSavingsTests(unittest.TestCase):
    def render(self, records):
        tree = ast.parse(SOURCE.read_text(encoding="utf-8"))
        helper = next(n for n in tree.body if isinstance(n, ast.FunctionDef)
                      and n.name == "render_signed_savings_summary")
        ui = FakeStreamlit()
        def call(method, path, token, payload):
            self.assertEqual((method, path, token, payload),
                ("POST", "/rest/v1/rpc/ara_savings_financial_summary", "test-token", {"p_entity": 42}))
            return records
        scope = dict(st=ui, call=call, Decimal=Decimal, InvalidOperation=InvalidOperation)
        exec(compile(ast.Module(body=[helper], type_ignores=[]), str(SOURCE), "exec"), scope)
        scope["render_signed_savings_summary"](42, "test-token")
        return ui

    def test_negative_savings(self):
        ui = self.render([{"measurement_status": "review_accepted_reference_only",
                          "signed_net_cash_savings": "-2100.00",
                          "signed_customer_cash_savings_after_fee": "-2100.00",
                          "simulated_performance_fee": 0,
                          "net_savings_percent": -21,
                          "recovered_hours": 800}])
        self.assertEqual(ui.metrics["Net cash savings before fee"], "-$2,100.00")
        self.assertEqual(ui.metrics["Simulated performance fee"], "$0.00")
        self.assertEqual(ui.metrics["Recovered employee hours (not cash)"], "800.00")
        self.assertTrue(any("not payable" in m for m in ui.messages))

    def test_positive_savings(self):
        ui = self.render([{"measurement_status": "review_accepted_reference_only",
                          "signed_net_cash_savings": "2900",
                          "signed_customer_cash_savings_after_fee": 2320,
                          "simulated_performance_fee": 580,
                          "net_savings_percent": 29}])
        self.assertEqual(ui.metrics["Net cash savings before fee"], "$2,900.00")
        self.assertEqual(ui.metrics["Customer cash savings after simulated fee"], "$2,320.00")
        self.assertEqual(ui.metrics["Net savings percentage"], "29.00%")

    def test_unreviewed_or_rejected_withheld(self):
        for status in ("awaiting_independent_review", "rejected", "unknown"):
            ui = self.render([{"measurement_status": status, "signed_net_cash_savings": 999}])
            self.assertFalse(ui.metrics)

    def test_missing_invalid_and_empty(self):
        ui = self.render([{"measurement_status": "review_accepted_reference_only",
                          "signed_net_cash_savings": "NaN"}])
        self.assertEqual(ui.metrics["Net cash savings before fee"], "Not available")
        self.assertFalse(self.render(None).metrics)
        self.assertFalse(self.render([]).metrics)

if __name__ == "__main__":
    unittest.main()
