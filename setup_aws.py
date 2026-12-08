"""
One-time AWS provisioning script for MediStock.
Creates the required DynamoDB tables and SNS topic (with optional email subscription)
using your configured AWS credentials or EC2 IAM Role.
"""

import argparse
import sys

import boto3
from botocore.exceptions import ClientError

from config import Config

TABLES = [
    (Config.DYNAMODB_USERS_TABLE, "email"),
    (Config.DYNAMODB_MEDICINES_TABLE, "medicine_id"),
    (Config.DYNAMODB_ALERTS_TABLE, "alert_id"),
]


def ensure_dynamodb_table(dynamodb_client, table_name: str, key_name: str) -> None:
    """Create a DynamoDB table if it does not already exist."""
    try:
        dynamodb_client.describe_table(TableName=table_name)
        print(f"[OK] DynamoDB table already exists: {table_name}")
        return
    except ClientError as exc:
        if exc.response["Error"]["Code"] != "ResourceNotFoundException":
            raise

    print(f"[CREATE] Creating DynamoDB table: {table_name} (key={key_name})...")
    dynamodb_client.create_table(
        TableName=table_name,
        KeySchema=[{"AttributeName": key_name, "KeyType": "HASH"}],
        AttributeDefinitions=[{"AttributeName": key_name, "AttributeType": "S"}],
        BillingMode="PAY_PER_REQUEST",
    )
    waiter = dynamodb_client.get_waiter("table_exists")
    waiter.wait(TableName=table_name)
    print(f"[READY] Table active: {table_name}")


def ensure_sns_topic(sns_client, topic_name: str, email: str | None = None) -> str:
    """Create (or retrieve) an SNS topic and optionally subscribe an email address."""
    response = sns_client.create_topic(Name=topic_name)
    topic_arn = response["TopicArn"]
    print(f"[OK] SNS Topic ARN: {topic_arn}")

    if email:
        sns_client.subscribe(TopicArn=topic_arn, Protocol="email", Endpoint=email)
        print(f"[ACTION REQUIRED] Confirmation email sent to {email}. Click the link in your inbox!")

    return topic_arn


def main() -> int:
    parser = argparse.ArgumentParser(description="Provision AWS DynamoDB tables and SNS topic for MediStock.")
    parser.add_argument("--region", default=Config.AWS_REGION, help="AWS region (default from config/env)")
    parser.add_argument("--topic-name", default="MediStock-Alerts", help="SNS topic name to create")
    parser.add_argument("--email", default="", help="Optional alert recipient email to subscribe to SNS")
    args = parser.parse_args()

    print(f"Connecting to AWS region: {args.region}")
    dynamodb = boto3.client("dynamodb", region_name=args.region)
    sns = boto3.client("sns", region_name=args.region)

    for table_name, key_name in TABLES:
        ensure_dynamodb_table(dynamodb, table_name, key_name)

    topic_arn = ensure_sns_topic(sns, args.topic_name, email=args.email.strip() or None)
    print("\nAdd these settings to your .env file:")
    print("STORAGE_MODE=aws")
    print(f"AWS_REGION={args.region}")
    print(f"SNS_TOPIC_ARN={topic_arn}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
