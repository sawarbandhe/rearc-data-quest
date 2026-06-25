"""Fetch US population from the DataUSA API and write it to S3 as JSON.

The original endpoint (datausa.io/api/data?drilldowns=Nation&measures=Population)
now returns 404 - DataUSA moved to a new tesseract backend. We try the old URL
first and fall back to the new one, keeping the {"data": [...]} shape either way.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
from urllib.error import URLError
from urllib.request import Request, urlopen

log = logging.getLogger("population_api")

LEGACY_URL = "https://datausa.io/api/data?drilldowns=Nation&measures=Population"
TESSERACT_URL = (
    "https://honolulu-api.datausa.io/tesseract/data.jsonrecords"
    "?cube=acs_yg_total_population_1&drilldowns=Nation,Year&measures=Population"
)
DEFAULT_CONTACT = os.environ.get("CONTACT_EMAIL", "sudhirsawarbandhe@gmail.com")


def _get_json(url: str, contact: str, timeout: int = 60) -> dict:
    req = Request(url, headers={"User-Agent": f"Rearc Data Quest population fetch ({contact})"})
    with urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read())


def fetch_population(contact: str = DEFAULT_CONTACT) -> dict:
    try:
        payload = _get_json(LEGACY_URL, contact)
        if payload.get("data"):
            log.info("got %d rows from the legacy endpoint", len(payload["data"]))
            return payload
    except (URLError, ValueError) as e:
        log.warning("legacy endpoint failed (%s), falling back", e)

    payload = _get_json(TESSERACT_URL, contact)
    log.info("got %d rows from the tesseract endpoint", len(payload.get("data", [])))
    return payload


def save_to_s3(payload: dict, bucket: str, key: str, s3_client=None) -> None:
    if s3_client is None:
        import boto3
        s3_client = boto3.client("s3")
    body = json.dumps(payload, indent=2).encode()
    s3_client.put_object(Bucket=bucket, Key=key, Body=body, ContentType="application/json")
    log.info("wrote s3://%s/%s (%d bytes)", bucket, key, len(body))


def run(bucket: str, key: str, contact: str = DEFAULT_CONTACT, s3_client=None) -> dict:
    payload = fetch_population(contact)
    save_to_s3(payload, bucket, key, s3_client)
    return {"key": key, "rows": len(payload.get("data", []))}


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    p = argparse.ArgumentParser()
    p.add_argument("--bucket", default=os.environ.get("BUCKET_NAME"),
                   required=os.environ.get("BUCKET_NAME") is None)
    p.add_argument("--key", default=os.environ.get("POPULATION_KEY", "population/population.json"))
    p.add_argument("--contact", default=DEFAULT_CONTACT)
    args = p.parse_args()
    print(run(args.bucket, args.key, args.contact))


if __name__ == "__main__":
    main()
