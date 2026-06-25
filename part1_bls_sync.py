"""Sync the BLS 'pr' time-series files into S3, keeping the bucket in step with
the source directory at https://download.bls.gov/pub/time.series/pr/.

BLS returns 403 for clients that don't identify themselves, so we send a
User-Agent with a contact address (see https://www.bls.gov/bls/pss.htm).
"""
from __future__ import annotations

import argparse
import logging
import os
import re
from dataclasses import dataclass
from typing import Dict, List
from urllib.parse import urljoin
from urllib.request import Request, urlopen

log = logging.getLogger("bls_sync")

DEFAULT_SOURCE_URL = "https://download.bls.gov/pub/time.series/pr/"
DEFAULT_CONTACT = os.environ.get("CONTACT_EMAIL", "sudhirsawarbandhe@gmail.com")

# BLS serves an IIS-style listing; each row is "<date> <size> <A HREF=...>name</A>".
LINK_RE = re.compile(r'<A HREF="([^"]+)">([^<]+)</A>', re.IGNORECASE)
ROW_RE = re.compile(r'(\d+)\s+<A HREF="([^"]+)">([^<]+)</A>', re.IGNORECASE)


@dataclass
class SourceFile:
    name: str
    url: str
    size: int | None


def _get(url: str, contact: str, timeout: int = 120) -> bytes:
    # A descriptive User-Agent with a contact address is what keeps BLS from 403ing us.
    req = Request(url, headers={"User-Agent": f"Rearc Data Quest BLS sync ({contact})"})
    with urlopen(req, timeout=timeout) as resp:
        return resp.read()


def list_source_files(source_url: str, contact: str = DEFAULT_CONTACT) -> List[SourceFile]:
    html = _get(source_url, contact, timeout=60).decode("utf-8", "replace")

    sizes = {href: int(size) for size, href, _ in ROW_RE.findall(html)}

    files = []
    for href, name in LINK_RE.findall(html):
        name = name.strip()
        if name.lower() == "[to parent directory]" or href.endswith("/"):
            continue
        files.append(SourceFile(name, urljoin(source_url, href), sizes.get(href)))

    log.info("source has %d files", len(files))
    return files


def list_s3_objects(s3, bucket: str, prefix: str) -> Dict[str, int]:
    existing: Dict[str, int] = {}
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix):
        for obj in page.get("Contents", []):
            name = obj["Key"][len(prefix):]
            if name:
                existing[name] = obj["Size"]
    return existing


def sync(bucket, prefix="bls/pr/", source_url=DEFAULT_SOURCE_URL,
         contact=DEFAULT_CONTACT, s3_client=None) -> dict:
    if not prefix.endswith("/"):
        prefix += "/"

    if s3_client is None:
        import boto3
        s3_client = boto3.client("s3")
    s3 = s3_client

    source = {f.name: f for f in list_source_files(source_url, contact)}
    existing = list_s3_objects(s3, bucket, prefix)

    uploaded, skipped, deleted = [], [], []

    for name, sf in source.items():
        # Same size as the listing means we already have this exact file.
        if name in existing and sf.size is not None and existing[name] == sf.size:
            skipped.append(name)
            continue
        log.info("uploading %s", name)
        s3.put_object(Bucket=bucket, Key=prefix + name, Body=_get(sf.url, contact))
        uploaded.append(name)

    for name in existing:
        if name not in source:
            log.info("deleting %s (gone from source)", name)
            s3.delete_object(Bucket=bucket, Key=prefix + name)
            deleted.append(name)

    log.info("%d uploaded, %d unchanged, %d deleted",
             len(uploaded), len(skipped), len(deleted))
    return {"source_count": len(source), "uploaded": uploaded,
            "skipped": skipped, "deleted": deleted}


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    p = argparse.ArgumentParser()
    p.add_argument("--bucket", default=os.environ.get("BUCKET_NAME"),
                   required=os.environ.get("BUCKET_NAME") is None)
    p.add_argument("--prefix", default=os.environ.get("BLS_PREFIX", "bls/pr/"))
    p.add_argument("--source-url", default=os.environ.get("BLS_SOURCE_URL", DEFAULT_SOURCE_URL))
    p.add_argument("--contact", default=DEFAULT_CONTACT)
    args = p.parse_args()
    print(sync(args.bucket, args.prefix, args.source_url, args.contact))


if __name__ == "__main__":
    main()
