from datetime import date, timedelta
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import MagicMock

from app import create_app
from services.storage import AWSStorage, enrich_medicine


class MediStockAppTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = Path(tempfile.mkdtemp(prefix="medistock_test_"))
        self.app = create_app(
            config_override={
                "TESTING": True,
                "SECRET_KEY": "test-secret",
                "STORAGE_MODE": "local",
                "LOCAL_DATA_DIR": str(self.temp_dir),
                "EXPIRY_WARNING_DAYS": 30,
            }
        )
        self.client = self.app.test_client()
        self.storage = self.app.extensions["storage"]

    def tearDown(self) -> None:
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def _register_and_login(self, name: str, email: str, password: str = "secret123") -> None:
        resp = self.client.post(
            "/register",
            data={
                "name": name,
                "email": email,
                "password": password,
                "confirm_password": password,
            },
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)
        login_resp = self.client.post(
            "/login",
            data={"email": email, "password": password},
            follow_redirects=True,
        )
        self.assertEqual(login_resp.status_code, 200)

    def test_health_endpoint(self) -> None:
        resp = self.client.get("/health")
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertEqual(data["status"], "ok")
        self.assertEqual(data["storage"], "local")

    def test_first_user_is_admin_and_rbac_enforced_for_pharmacist(self) -> None:
        # First user becomes Admin
        self._register_and_login("Admin User", "admin@hospital.org")
        admin_record = self.storage.get_user_by_email("admin@hospital.org")
        self.assertEqual(admin_record["role"], "admin")
        self.assertNotEqual(admin_record["password_hash"], "secret123")

        # Admin can access /users and /inventory/add
        self.assertEqual(self.client.get("/users").status_code, 200)
        self.assertEqual(self.client.get("/inventory/add").status_code, 200)

        # Logout and register second user -> Pharmacist
        self.client.get("/logout", follow_redirects=True)
        self._register_and_login("Staff Pharmacist", "staff@hospital.org")
        staff_record = self.storage.get_user_by_email("staff@hospital.org")
        self.assertEqual(staff_record["role"], "pharmacist")

        # Pharmacist can view dashboard & inventory, but gets 403 on admin routes
        self.assertEqual(self.client.get("/dashboard").status_code, 200)
        self.assertEqual(self.client.get("/inventory").status_code, 200)
        self.assertEqual(self.client.get("/inventory/add").status_code, 403)
        self.assertEqual(self.client.get("/users").status_code, 403)

    def test_medicine_crud_dispense_and_low_stock_alert(self) -> None:
        self._register_and_login("Admin User", "admin@hospital.org")
        future_date = (date.today() + timedelta(days=120)).strftime("%Y-%m-%d")

        # Add medicine above threshold
        resp = self.client.post(
            "/inventory/add",
            data={
                "name": "Amoxicillin 500mg",
                "category": "Antibiotics",
                "batch_number": "AMX-01",
                "manufacturer": "Sun Pharma",
                "quantity": "15",
                "threshold": "10",
                "unit": "boxes",
                "expiry_date": future_date,
            },
            follow_redirects=True,
        )
        self.assertEqual(resp.status_code, 200)
        meds = self.storage.list_medicines()
        self.assertEqual(len(meds), 1)
        med_id = meds[0]["medicine_id"]
        self.assertEqual(len(self.storage.list_alerts()), 0)

        # Dispense 7 units -> remaining 8 (< threshold 10) -> should trigger alert!
        disp_resp = self.client.post(
            f"/inventory/adjust/{med_id}",
            data={"action": "dispense", "amount": "7"},
            follow_redirects=True,
        )
        self.assertEqual(disp_resp.status_code, 200)
        updated = self.storage.get_medicine(med_id)
        self.assertEqual(updated["quantity"], 8)

        alerts = self.storage.list_alerts()
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0]["alert_type"], "LOW_STOCK")
        self.assertIn("Amoxicillin 500mg", alerts[0]["subject"])

        # Cannot dispense more than available stock
        over_resp = self.client.post(
            f"/inventory/adjust/{med_id}",
            data={"action": "dispense", "amount": "50"},
            follow_redirects=True,
        )
        self.assertIn(b"Cannot dispense 50 units", over_resp.data)
        self.assertEqual(self.storage.get_medicine(med_id)["quantity"], 8)

        # Restock 20 units -> 28
        self.client.post(
            f"/inventory/adjust/{med_id}",
            data={"action": "restock", "amount": "20"},
            follow_redirects=True,
        )
        self.assertEqual(self.storage.get_medicine(med_id)["quantity"], 28)

        # Edit medicine
        self.client.post(
            f"/inventory/edit/{med_id}",
            data={
                "name": "Amoxicillin 500mg Forte",
                "category": "Antibiotics",
                "batch_number": "AMX-01",
                "manufacturer": "Cipla",
                "quantity": "28",
                "threshold": "10",
                "unit": "boxes",
                "expiry_date": future_date,
            },
            follow_redirects=True,
        )
        self.assertEqual(self.storage.get_medicine(med_id)["name"], "Amoxicillin 500mg Forte")

        # Delete medicine
        self.client.post(f"/inventory/delete/{med_id}", follow_redirects=True)
        self.assertEqual(len(self.storage.list_medicines()), 0)

    def test_expiry_and_audit_report(self) -> None:
        self._register_and_login("Admin User", "admin@hospital.org")
        soon_date = (date.today() + timedelta(days=10)).strftime("%Y-%m-%d")
        past_date = (date.today() - timedelta(days=5)).strftime("%Y-%m-%d")

        soon_med = enrich_medicine(
            {"medicine_id": "1", "name": "Insulin", "quantity": 20, "threshold": 5, "expiry_date": soon_date}
        )
        expired_med = enrich_medicine(
            {"medicine_id": "2", "name": "Cough Syrup", "quantity": 0, "threshold": 5, "expiry_date": past_date}
        )
        self.assertEqual(soon_med["expiry_status"], "expiring_soon")
        self.assertEqual(expired_med["expiry_status"], "expired")
        self.assertEqual(expired_med["stock_status"], "out_of_stock")

        # Add low-stock expiring medicine and run audit
        self.client.post(
            "/inventory/add",
            data={
                "name": "Insulin Pen",
                "category": "Diabetes Care",
                "batch_number": "INS-99",
                "manufacturer": "Novo",
                "quantity": "3",
                "threshold": "10",
                "unit": "vials",
                "expiry_date": soon_date,
            },
            follow_redirects=True,
        )
        audit_resp = self.client.post("/alerts/audit", follow_redirects=True)
        self.assertEqual(audit_resp.status_code, 200)
        alerts = self.storage.list_alerts()
        self.assertTrue(any(a["alert_type"] == "AUDIT_REPORT" for a in alerts))

    def test_aws_storage_sns_and_dynamodb_integration_mock(self) -> None:
        mock_ddb = MagicMock()
        mock_users_tbl = MagicMock()
        mock_meds_tbl = MagicMock()
        mock_alerts_tbl = MagicMock()
        mock_ddb.Table.side_effect = [mock_users_tbl, mock_meds_tbl, mock_alerts_tbl]

        mock_sns = MagicMock()
        mock_sns.publish.return_value = {"MessageId": "sns-msg-12345"}

        aws_storage = AWSStorage(
            region_name="us-east-1",
            users_table_name="MediStock_Users",
            medicines_table_name="MediStock_Medicines",
            alerts_table_name="MediStock_Alerts",
            sns_topic_arn="arn:aws:sns:us-east-1:123456789012:MediStock-Alerts",
            dynamodb_resource=mock_ddb,
            sns_client=mock_sns,
        )

        ok, status = aws_storage.send_notification("Low Stock: Paracetamol", "Only 2 left")
        self.assertTrue(ok)
        self.assertIn("sns-msg-12345", status)
        mock_sns.publish.assert_called_once()

        aws_storage.create_medicine({"medicine_id": "MED1", "name": "Paracetamol", "quantity": 2})
        mock_meds_tbl.put_item.assert_called_once()


if __name__ == "__main__":
    unittest.main()
