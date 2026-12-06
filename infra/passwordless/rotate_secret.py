import hashlib
import hmac
import json
import logging
import os
import time
from typing import Any
import urllib.error
import urllib.request

import boto3

logger = logging.getLogger()
logger.setLevel(logging.INFO)


def _sign_request(
    key_value: str,
    signing_secret: str,
    method: str,
    path: str,
    body_bytes: bytes = b"",
) -> dict[str, str]:
  """Build custom authentication and HMAC request headers."""
  timestamp = str(int(time.time()))
  canonical = f"{timestamp}.{method.upper()}.{path}.".encode("utf-8") + body_bytes
  digest = hmac.new(
      signing_secret.encode("utf-8"),
      canonical,
      hashlib.sha256,
  ).hexdigest()
  return {
      "X-API-Key": key_value,
      "X-Timestamp": timestamp,
      "X-Signature": f"sha256={digest}",
      "Content-Type": "application/json",
  }


def create_secret(client: Any, arn: str, token: str) -> None:
  """Generate a new API key and store it under AWSPENDING."""
  current_resp = client.get_secret_value(SecretId=arn, VersionStage="AWSCURRENT")
  current_payload = json.loads(current_resp.get("SecretString") or "{}")

  try:
    client.get_secret_value(
        SecretId=arn, VersionId=token, VersionStage="AWSPENDING"
    )
    logger.info("createSecret: AWSPENDING already exists for token %s", token)
    return
  except client.exceptions.ResourceNotFoundException:
    pass

  new_key = client.get_random_password(
      PasswordLength=40,
      ExcludeCharacters="/@\"'\\",
      RequireEachIncludedType=True,
  )["RandomPassword"]

  next_payload = dict(current_payload)
  next_payload["api_key"] = new_key

  client.put_secret_value(
      SecretId=arn,
      ClientRequestToken=token,
      SecretString=json.dumps(next_payload),
      VersionStages=["AWSPENDING"],
  )
  logger.info("createSecret: Stored AWSPENDING version for %s", arn)


def set_secret(client: Any, arn: str, token: str) -> None:
  """Activate the AWSPENDING API key on the target custom service."""
  pending_resp = client.get_secret_value(
      SecretId=arn, VersionId=token, VersionStage="AWSPENDING"
  )
  payload = json.loads(pending_resp.get("SecretString") or "{}")

  body_bytes = json.dumps({
      "api_key": payload["api_key"],
      "status": "active",
  }).encode("utf-8")
  headers = _sign_request(
      key_value=payload["admin_key"],
      signing_secret=payload["signing_secret"],
      method="POST",
      path=payload.get("rotation_path", "/v1/keys"),
      body_bytes=body_bytes,
  )

  req = urllib.request.Request(
      url=payload["rotation_endpoint"],
      data=body_bytes,
      headers=headers,
      method="POST",
  )
  try:
    with urllib.request.urlopen(req, timeout=10) as resp:
      if resp.status not in (200, 201, 204):
        raise RuntimeError(f"Key activation returned status {resp.status}")
  except urllib.error.URLError as exc:
    raise RuntimeError("Failed to activate AWSPENDING key") from exc

  logger.info("setSecret: Activated AWSPENDING key for token %s", token)


def test_secret(client: Any, arn: str, token: str) -> None:
  """Verify the AWSPENDING API key against the target custom service."""
  pending_resp = client.get_secret_value(
      SecretId=arn, VersionId=token, VersionStage="AWSPENDING"
  )
  payload = json.loads(pending_resp.get("SecretString") or "{}")

  headers = _sign_request(
      key_value=payload["api_key"],
      signing_secret=payload["signing_secret"],
      method="GET",
      path=payload.get("healthcheck_path", "/v1/health"),
      body_bytes=b"",
  )

  req = urllib.request.Request(
      url=payload["healthcheck_url"],
      headers=headers,
      method="GET",
  )
  try:
    with urllib.request.urlopen(req, timeout=10) as resp:
      if resp.status != 200:
        raise RuntimeError(f"Key check returned status {resp.status}")
  except urllib.error.URLError as exc:
    raise RuntimeError("Failed to verify AWSPENDING key") from exc

  logger.info("testSecret: Verified AWSPENDING key for token %s", token)


def finish_secret(client: Any, arn: str, token: str) -> None:
  """Promote AWSPENDING to AWSCURRENT and retire prior AWSCURRENT."""
  metadata = client.describe_secret(SecretId=arn)
  current_version = None
  for version_id, stages in metadata.get("VersionIdsToStages", {}).items():
    if "AWSCURRENT" in stages:
      current_version = version_id
      break

  if current_version == token:
    logger.info("finishSecret: Token %s is already AWSCURRENT", token)
    return

  client.update_secret_version_stage(
      SecretId=arn,
      VersionStage="AWSCURRENT",
      MoveToVersionId=token,
      RemoveFromVersionId=current_version,
  )
  logger.info(
      "finishSecret: Promoted %s to AWSCURRENT (was %s)", token, current_version
  )


def lambda_handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
  arn = event["SecretId"]
  token = event["ClientRequestToken"]
  step = event["Step"]

  region = os.getenv("AWS_REGION", "us-west-2")
  client = boto3.client("secretsmanager", region_name=region)

  metadata = client.describe_secret(SecretId=arn)
  if not metadata.get("RotationEnabled"):
    raise ValueError(f"Rotation not enabled for secret {arn}")

  versions = metadata.get("VersionIdsToStages", {})
  if token not in versions:
    raise ValueError(f"Version {token} not found for secret {arn}")

  stages = versions[token]
  if "AWSCURRENT" in stages:
    return {"statusCode": 200, "step": step, "status": "already_current"}
  if "AWSPENDING" not in stages:
    raise ValueError(f"Version {token} is not marked AWSPENDING")

  handlers = {
      "createSecret": create_secret,
      "setSecret": set_secret,
      "testSecret": test_secret,
      "finishSecret": finish_secret,
  }
  if step not in handlers:
    raise ValueError(f"Unsupported rotation step: {step}")

  handlers[step](client, arn, token)
  return {"statusCode": 200, "step": step}
