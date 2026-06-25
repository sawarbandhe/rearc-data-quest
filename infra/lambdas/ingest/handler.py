"""Daily ingest Lambda: runs Part 1 (BLS sync) and Part 2 (population fetch).

The part1/part2 modules are copied next to this handler at deploy time (see
infra/app.py) so they import as plain modules inside the package.
"""
import logging
import os

import part1_bls_sync
import part2_population_api

logging.getLogger().setLevel(logging.INFO)
log = logging.getLogger("ingest")


def handler(event, context):
    bucket = os.environ["BUCKET_NAME"]
    contact = os.environ.get("CONTACT_EMAIL", "sudhirsawarbandhe@gmail.com")
    bls_prefix = os.environ.get("BLS_PREFIX", "bls/pr/")
    population_key = os.environ.get("POPULATION_KEY", "population/population.json")

    part1 = part1_bls_sync.sync(bucket=bucket, prefix=bls_prefix, contact=contact)
    part2 = part2_population_api.run(bucket=bucket, key=population_key, contact=contact)

    result = {"part1": part1, "part2": part2}
    log.info("ingest done: %s", result)
    return result
