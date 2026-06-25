"""Analytics Lambda (SQS consumer): computes the Part 3 reports and logs them.

Triggered when the population JSON lands in S3 (S3 -> SQS -> this function).
Reads both datasets from S3, builds the three reports, and logs them to
CloudWatch. Logging the results is all the quest asks for here.
"""
import io
import json
import logging
import os
import time

import boto3
import pandas as pd

logging.getLogger().setLevel(logging.INFO)
log = logging.getLogger("analytics")

s3 = boto3.client("s3")


def get_object(bucket, key, attempts=5, delay=2):
    """Read an S3 object, retrying briefly on NoSuchKey.

    The ingest Lambda writes the BLS files and then population.json; the latter is
    what triggers us. S3 notifications are at-least-once and a just-written object
    can momentarily 404, so a short retry keeps us to a single clean invocation
    instead of leaning on the SQS redelivery.
    """
    for i in range(attempts):
        try:
            return s3.get_object(Bucket=bucket, Key=key)["Body"].read()
        except s3.exceptions.NoSuchKey:
            if i == attempts - 1:
                raise
            log.info("waiting for s3://%s/%s (attempt %d)", bucket, key, i + 1)
            time.sleep(delay)


def load_bls(bucket, key):
    df = pd.read_csv(io.BytesIO(get_object(bucket, key)), sep="\t")
    df.columns = [c.strip() for c in df.columns]
    for c in df.select_dtypes(include="object"):
        df[c] = df[c].str.strip()
    df["value"] = pd.to_numeric(df["value"], errors="coerce")
    df["year"] = pd.to_numeric(df["year"], errors="coerce").astype("Int64")
    return df


def load_population(bucket, key):
    pop = pd.json_normalize(json.loads(get_object(bucket, key))["data"])
    rename = {"Year": "year", "ID Year": "year", "Population": "population"}
    pop = pop.rename(columns={k: v for k, v in rename.items() if k in pop.columns})
    pop["year"] = pd.to_numeric(pop["year"], errors="coerce").astype("Int64")
    pop["population"] = pd.to_numeric(pop["population"], errors="coerce")
    return pop[["year", "population"]].dropna()


def population_stats(pop):
    window = pop[(pop["year"] >= 2013) & (pop["year"] <= 2018)]
    stats = {
        "years": "2013-2018",
        "mean": float(window["population"].mean()),
        "std": float(window["population"].std()),
    }
    log.info("population 2013-2018: %s", stats)
    return stats


def best_year(bls):
    grouped = bls.groupby(["series_id", "year"], as_index=False)["value"].sum()
    best = grouped.loc[grouped.groupby("series_id")["value"].idxmax()]
    best = best.sort_values("series_id").reset_index(drop=True)
    log.info("best year per series (%d series):\n%s", len(best), best.to_string(index=False))
    return best


def series_with_population(bls, pop):
    subset = bls[(bls["series_id"] == "PRS30006032") & (bls["period"] == "Q01")]
    subset = subset[["series_id", "year", "period", "value"]]
    merged = subset.merge(pop, on="year", how="left").rename(columns={"population": "Population"})
    log.info("PRS30006032 Q01 with population:\n%s", merged.to_string(index=False))
    return merged


def handler(event, context):
    bucket = os.environ["BUCKET_NAME"]
    bls_key = os.environ.get("BLS_KEY", "bls/pr/pr.data.0.Current")
    population_key = os.environ.get("POPULATION_KEY", "population/population.json")

    records = event.get("Records", [{}])
    log.info("processing %d SQS record(s)", len(records))

    bls = load_bls(bucket, bls_key)
    pop = load_population(bucket, population_key)

    population_stats(pop)
    best_year(bls)
    series_with_population(bls, pop)

    return {"status": "ok", "records": len(records)}
