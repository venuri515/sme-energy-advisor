"""Helpers for talking to the deployed stack.

call_lambda   : POST to the Lambda Function URL with a signed (SigV4) request.
upload_and_wait: put a CSV in the uploads bucket, then wait for the processor's report.
The identity comes from an AWS profile (default: sme-agent, which may only do these two things).
boto3 is imported inside the functions so the rest of the app still runs if it is missing."""
import json
import os
import re
import time
import urllib.error
import urllib.request

REGION = "ap-southeast-2"
DEFAULT_PROFILE = os.environ.get("SME_AWS_PROFILE", "sme-agent")


def _session(profile):
    import boto3

    session = boto3.Session(profile_name=(profile if profile is not None else DEFAULT_PROFILE) or None, region_name=REGION)
    if session.get_credentials() is None:
        raise RuntimeError("No AWS credentials found for this profile. Run: aws configure --profile sme-agent")
    return session


def call_lambda(url: str, event: dict, profile: str | None = None, timeout: int = 30):
    """POST `event` as JSON to the Function URL. Returns (http_status, parsed_body, milliseconds)."""
    from botocore.auth import SigV4Auth
    from botocore.awsrequest import AWSRequest

    credentials = _session(profile).get_credentials()
    body = json.dumps(event).encode()
    signed = AWSRequest(method="POST", url=url, data=body, headers={"content-type": "application/json"})
    SigV4Auth(credentials.get_frozen_credentials(), "lambda", REGION).add_auth(signed)
    request = urllib.request.Request(url, data=body, headers=dict(signed.headers), method="POST")

    started = time.perf_counter()
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            status, text = response.status, response.read().decode()
    except urllib.error.HTTPError as err:
        status, text = err.code, err.read().decode()
    elapsed_ms = (time.perf_counter() - started) * 1000

    try:
        data = json.loads(text)
    except ValueError:
        data = {"raw": text}
    return status, data, elapsed_ms


def upload_and_wait(bucket: str, filename: str, data: bytes, profile: str | None = None, wait_seconds: int = 30):
    """Upload `data` to uploads/ and poll for results/<name>.json.
    Returns (stored name, report dict or None if no report appeared in time, seconds waited).
    Without list permission S3 answers 403, not 404, for a key that does not exist yet,
    so both mean 'not there yet' until the time runs out."""
    from botocore.exceptions import ClientError

    s3 = _session(profile).client("s3", region_name=REGION)
    safe = re.sub(r"[^A-Za-z0-9._-]", "_", filename)
    if not safe.lower().endswith(".csv"):
        safe += ".csv"
    name = f"{int(time.time())}-{safe}"

    started = time.time()
    s3.put_object(Bucket=bucket, Key=f"uploads/{name}", Body=data, ContentType="text/csv")
    while time.time() - started < wait_seconds:
        try:
            body = s3.get_object(Bucket=bucket, Key=f"results/{name}.json")["Body"].read()
            return name, json.loads(body), time.time() - started
        except ClientError as err:
            if err.response["Error"]["Code"] not in ("NoSuchKey", "AccessDenied", "403"):
                raise
        time.sleep(1.0)
    return name, None, time.time() - started