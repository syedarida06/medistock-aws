from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
import json
from pathlib import Path
import threading
from typing import Any
import uuid


def utc_now_iso() -> str:
    """Return current UTC timestamp formatted as ISO-8601."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


def _normalize_item(item: dict[str, Any]) -> dict[str, Any]:
    """Convert DynamoDB Decimal values into standard ints/floats."""
    normalized: dict[str, Any] = {}
    for key, val in item.items():
        if isinstance(val, Decimal):
            normalized[key] = int(val) if val % 1 == 0 else float(val)
        else:
            normalized[key] = val
    return normalized


def enrich_medicine(medicine: dict[str, Any], expiry_warning_days: int = 30, today: date | None = None) -> dict[str, Any]:
    """Compute real-time stock and expiry status flags for a medicine record."""
    med = _normalize_item(dict(medicine))
    qty = int(med.get("quantity", 0))
    threshold = int(med.get("threshold", 10))
    med["quantity"] = qty
    med["threshold"] = threshold

    current_day = today or date.today()
    expiry_str = str(med.get("expiry_date", "")).strip()
    days_to_expiry: int | None = None
    expiry_status = "unknown"

    if expiry_str:
        try:
            exp_date = datetime.strptime(expiry_str, "%Y-%m-%d").date()
            days_to_expiry = (exp_date - current_day).days
            if days_to_expiry < 0:
                expiry_status = "expired"
            elif days_to_expiry <= expiry_warning_days:
                expiry_status = "expiring_soon"
            else:
                expiry_status = "valid"
        except ValueError:
            expiry_status = "unknown"

    if qty <= 0:
        stock_status = "out_of_stock"
        stock_label = "Out of Stock"
    elif qty < threshold:
        stock_status = "low_stock"
        stock_label = "Low Stock"
    else:
        stock_status = "healthy"
        stock_label = "In Stock"

    med["days_to_expiry"] = days_to_expiry
    med["expiry_status"] = expiry_status
    med["stock_status"] = stock_status
    med["stock_label"] = stock_label
    med["is_below_threshold"] = qty < threshold
    return med


class LocalStorage:
    """JSON-backed local storage mimicking DynamoDB and SNS for offline development/testing."""

    mode_label = "Local Simulation Mode (JSON + Alert Log)"

    def __init__(self, data_dir: str | Path) -> None:
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self.users_file = self.data_dir / "users.json"
        self.medicines_file = self.data_dir / "medicines.json"
        self.alerts_file = self.data_dir / "alerts.json"

    def _read_list(self, path: Path) -> list[dict[str, Any]]:
        if not path.exists():
            return []
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else []
        except (json.JSONDecodeError, OSError):
            return []

    def _write_list(self, path: Path, items: list[dict[str, Any]]) -> None:
        path.write_text(json.dumps(items, indent=2), encoding="utf-8")

    # --- Users ---
    def count_users(self) -> int:
        with self._lock:
            return len(self._read_list(self.users_file))

    def get_user_by_email(self, email: str) -> dict[str, Any] | None:
        email_norm = email.strip().lower()
        with self._lock:
            for user in self._read_list(self.users_file):
                if user.get("email", "").lower() == email_norm:
                    return dict(user)
        return None

    def create_user(self, user_data: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            users = self._read_list(self.users_file)
            users.append(user_data)
            self._write_list(self.users_file, users)
        return dict(user_data)

    def list_users(self) -> list[dict[str, Any]]:
        with self._lock:
            users = self._read_list(self.users_file)
        return sorted(users, key=lambda u: u.get("created_at", ""), reverse=True)

    def update_user_role(self, email: str, role: str) -> bool:
        email_norm = email.strip().lower()
        with self._lock:
            users = self._read_list(self.users_file)
            for user in users:
                if user.get("email", "").lower() == email_norm:
                    user["role"] = role
                    self._write_list(self.users_file, users)
                    return True
        return False

    # --- Medicines ---
    def list_medicines(self) -> list[dict[str, Any]]:
        with self._lock:
            items = self._read_list(self.medicines_file)
        return sorted(items, key=lambda m: m.get("name", "").lower())

    def get_medicine(self, medicine_id: str) -> dict[str, Any] | None:
        with self._lock:
            for med in self._read_list(self.medicines_file):
                if med.get("medicine_id") == medicine_id:
                    return dict(med)
        return None

    def create_medicine(self, med_data: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            items = self._read_list(self.medicines_file)
            items.append(med_data)
            self._write_list(self.medicines_file, items)
        return dict(med_data)

    def update_medicine(self, medicine_id: str, updates: dict[str, Any]) -> dict[str, Any] | None:
        with self._lock:
            items = self._read_list(self.medicines_file)
            for idx, med in enumerate(items):
                if med.get("medicine_id") == medicine_id:
                    med.update(updates)
                    items[idx] = med
                    self._write_list(self.medicines_file, items)
                    return dict(med)
        return None

    def delete_medicine(self, medicine_id: str) -> bool:
        with self._lock:
            items = self._read_list(self.medicines_file)
            remaining = [m for m in items if m.get("medicine_id") != medicine_id]
            if len(remaining) == len(items):
                return False
            self._write_list(self.medicines_file, remaining)
            return True

    # --- Alerts & Notifications ---
    def send_notification(self, subject: str, message: str) -> tuple[bool, str]:
        """Simulate SNS publishing locally; always returns delivery info for audit logging."""
        return True, "Simulated SNS Email (Local Mode)"

    def log_alert(self, alert_data: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            alerts = self._read_list(self.alerts_file)
            alerts.append(alert_data)
            self._write_list(self.alerts_file, alerts)
        return dict(alert_data)

    def list_alerts(self) -> list[dict[str, Any]]:
        with self._lock:
            alerts = self._read_list(self.alerts_file)
        return sorted(alerts, key=lambda a: a.get("created_at", ""), reverse=True)

    def health_check(self) -> dict[str, Any]:
        return {"status": "ok", "storage": "local", "data_dir": str(self.data_dir)}


class AWSStorage:
    """AWS DynamoDB + Amazon SNS backend using boto3."""

    mode_label = "AWS Cloud Mode (DynamoDB + SNS)"

    def __init__(
        self,
        region_name: str,
        users_table_name: str,
        medicines_table_name: str,
        alerts_table_name: str,
        sns_topic_arn: str,
        dynamodb_resource: Any = None,
        sns_client: Any = None,
    ) -> None:
        if dynamodb_resource is None or sns_client is None:
            import boto3

            dynamodb_resource = dynamodb_resource or boto3.resource("dynamodb", region_name=region_name)
            sns_client = sns_client or boto3.client("sns", region_name=region_name)

        self.region_name = region_name
        self.users_table = dynamodb_resource.Table(users_table_name)
        self.medicines_table = dynamodb_resource.Table(medicines_table_name)
        self.alerts_table = dynamodb_resource.Table(alerts_table_name)
        self.sns_client = sns_client
        self.sns_topic_arn = sns_topic_arn

    def _scan_all(self, table: Any) -> list[dict[str, Any]]:
        response = table.scan()
        items = list(response.get("Items", []))
        while "LastEvaluatedKey" in response:
            response = table.scan(ExclusiveStartKey=response["LastEvaluatedKey"])
            items.extend(response.get("Items", []))
        return [_normalize_item(item) for item in items]

    # --- Users ---
    def count_users(self) -> int:
        response = self.users_table.scan(Select="COUNT")
        return int(response.get("Count", 0))

    def get_user_by_email(self, email: str) -> dict[str, Any] | None:
        response = self.users_table.get_item(Key={"email": email.strip().lower()})
        item = response.get("Item")
        return _normalize_item(item) if item else None

    def create_user(self, user_data: dict[str, Any]) -> dict[str, Any]:
        self.users_table.put_item(Item=user_data)
        return dict(user_data)

    def list_users(self) -> list[dict[str, Any]]:
        users = self._scan_all(self.users_table)
        return sorted(users, key=lambda u: u.get("created_at", ""), reverse=True)

    def update_user_role(self, email: str, role: str) -> bool:
        email_norm = email.strip().lower()
        if not self.get_user_by_email(email_norm):
            return False
        self.users_table.update_item(
            Key={"email": email_norm},
            UpdateExpression="SET #r = :role",
            ExpressionAttributeNames={"#r": "role"},
            ExpressionAttributeValues={":role": role},
        )
        return True

    # --- Medicines ---
    def list_medicines(self) -> list[dict[str, Any]]:
        items = self._scan_all(self.medicines_table)
        return sorted(items, key=lambda m: m.get("name", "").lower())

    def get_medicine(self, medicine_id: str) -> dict[str, Any] | None:
        response = self.medicines_table.get_item(Key={"medicine_id": medicine_id})
        item = response.get("Item")
        return _normalize_item(item) if item else None

    def create_medicine(self, med_data: dict[str, Any]) -> dict[str, Any]:
        self.medicines_table.put_item(Item=med_data)
        return dict(med_data)

    def update_medicine(self, medicine_id: str, updates: dict[str, Any]) -> dict[str, Any] | None:
        existing = self.get_medicine(medicine_id)
        if not existing:
            return None
        existing.update(updates)
        self.medicines_table.put_item(Item=existing)
        return existing

    def delete_medicine(self, medicine_id: str) -> bool:
        existing = self.get_medicine(medicine_id)
        if not existing:
            return False
        self.medicines_table.delete_item(Key={"medicine_id": medicine_id})
        return True

    # --- Alerts & SNS ---
    def send_notification(self, subject: str, message: str) -> tuple[bool, str]:
        if not self.sns_topic_arn:
            return False, "SNS_TOPIC_ARN not configured"
        try:
            response = self.sns_client.publish(
                TopicArn=self.sns_topic_arn,
                Subject=subject[:100],  # AWS SNS subject limit is 100 chars
                Message=message,
            )
            msg_id = response.get("MessageId", "sent")
            return True, f"AWS SNS Published (MessageId: {msg_id})"
        except Exception as exc:  # noqa: BLE001 - surface AWS error cleanly in alert logs
            return False, f"SNS Error: {exc}"

    def log_alert(self, alert_data: dict[str, Any]) -> dict[str, Any]:
        self.alerts_table.put_item(Item=alert_data)
        return dict(alert_data)

    def list_alerts(self) -> list[dict[str, Any]]:
        alerts = self._scan_all(self.alerts_table)
        return sorted(alerts, key=lambda a: a.get("created_at", ""), reverse=True)

    def health_check(self) -> dict[str, Any]:
        return {
            "status": "ok",
            "storage": "aws",
            "region": self.region_name,
            "sns_configured": bool(self.sns_topic_arn),
        }


def trigger_stock_alert_if_needed(
    storage: LocalStorage | AWSStorage,
    medicine: dict[str, Any],
    triggered_by: str,
    expiry_warning_days: int = 30,
) -> dict[str, Any] | None:
    """Check stock threshold and send + log an alert when stock falls below threshold."""
    enriched = enrich_medicine(medicine, expiry_warning_days=expiry_warning_days)
    qty = enriched["quantity"]
    threshold = enriched["threshold"]

    if qty >= threshold:
        return None

    alert_type = "OUT_OF_STOCK" if qty == 0 else "LOW_STOCK"
    subject = f"[MediStock Alert] {enriched['stock_label']}: {enriched['name']}"
    message = (
        f"Automated MediStock Inventory Alert\n"
        f"-----------------------------------\n"
        f"Alert Type       : {enriched['stock_label']}\n"
        f"Medicine Name    : {enriched['name']}\n"
        f"Batch Number     : {enriched['batch_number']}\n"
        f"Current Quantity : {qty} {enriched.get('unit', 'units')}\n"
        f"Min Threshold    : {threshold} {enriched.get('unit', 'units')}\n"
        f"Expiry Date      : {enriched['expiry_date']}\n"
        f"Updated By       : {triggered_by}\n"
        f"Timestamp        : {utc_now_iso()}\n\n"
        f"Action Required: Please restock this medicine promptly to prevent shortages."
    )

    sent_ok, delivery_status = storage.send_notification(subject, message)
    alert_record = {
        "alert_id": str(uuid.uuid4()),
        "medicine_id": enriched["medicine_id"],
        "medicine_name": enriched["name"],
        "batch_number": enriched["batch_number"],
        "alert_type": alert_type,
        "quantity": qty,
        "threshold": threshold,
        "subject": subject,
        "message": message,
        "delivery_status": delivery_status,
        "delivered": sent_ok,
        "triggered_by": triggered_by,
        "created_at": utc_now_iso(),
    }
    return storage.log_alert(alert_record)


def create_storage(config: Any) -> LocalStorage | AWSStorage:
    """Instantiate the configured storage backend."""
    if getattr(config, "STORAGE_MODE", "local") == "aws":
        return AWSStorage(
            region_name=config.AWS_REGION,
            users_table_name=config.DYNAMODB_USERS_TABLE,
            medicines_table_name=config.DYNAMODB_MEDICINES_TABLE,
            alerts_table_name=config.DYNAMODB_ALERTS_TABLE,
            sns_topic_arn=config.SNS_TOPIC_ARN,
        )
    return LocalStorage(data_dir=config.LOCAL_DATA_DIR)
