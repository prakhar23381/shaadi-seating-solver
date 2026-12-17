"""Phase 0 health check: proves the Lambda can reach DynamoDB and S3."""
import json
import os
import time

import boto3

_ddb = boto3.resource("dynamodb")
_s3 = boto3.client("s3")


def handler(event, context):
    table = _ddb.Table(os.environ["TABLE_NAME"])
    now = int(time.time())
    table.put_item(Item={"pk": "HEALTH", "sk": "last", "at": now, "expires_at": now + 3600})
    item = table.get_item(Key={"pk": "HEALTH", "sk": "last"}).get("Item", {})
    _s3.head_bucket(Bucket=os.environ["BUCKET_NAME"])
    return {
        "statusCode": 200,
        "headers": {"content-type": "application/json"},
        "body": json.dumps({"ok": True, "service": "shaadi-seating", "dynamodb": bool(item), "s3": True,
                            "request_id": context.aws_request_id}),
    }
