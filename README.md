# Rearc Data Quest

A small data pipeline that pulls two public datasets into S3, runs some analytics on
them, and ships as CDK so the whole thing runs daily on AWS.

Flow: EventBridge fires the ingest Lambda once a day. It syncs the BLS `pr/` files
and fetches the DataUSA population JSON into S3. Writing the population JSON triggers
an S3 notification to an SQS queue, and the analytics Lambda drains the queue and
logs the Part 3 reports to CloudWatch.

## Layout

| Path | What |
|------|------|
| `part1_bls_sync.py` | Part 1 - sync BLS `pr/` to S3 (add/update/delete, idempotent) |
| `part2_population_api.py` | Part 2 - fetch DataUSA population, save JSON to S3 |
| `part3_analysis.ipynb` | Part 3 - the three reports, with outputs |
| `data/` | local copies of both datasets so the notebook runs offline |
| `infra/` | Part 4 - CDK app, plus the two Lambda handlers under `infra/lambdas/` |

## Part 1 - BLS to S3

Source: https://download.bls.gov/pub/time.series/pr/

It parses the directory listing instead of hard-coding names, so files added or
removed upstream are handled automatically. Each file is compared to what's already
in S3 by size: new/changed ones get uploaded, files that disappeared upstream get
deleted, and unchanged ones are left alone (so it never re-uploads the same file).

BLS sends back a 403 if you hit it without identifying yourself, so every request
carries a User-Agent with a contact email per their policy
(https://www.bls.gov/bls/pss.htm).

```bash
python part1_bls_sync.py --bucket rearc-data-quest-sudhir --prefix bls/pr/
```

## Part 2 - Population API to S3

The endpoint in the quest (`datausa.io/api/data?drilldowns=Nation&measures=Population`)
returns 404 now - DataUSA moved to a new backend. The script tries the old URL first
and falls back to the current one, keeping the same `{"data": [...]}` JSON shape.

```bash
python part2_population_api.py --bucket rearc-data-quest-sudhir --key population/population.json
```

## Part 3 - Analytics

`part3_analysis.ipynb` (outputs saved). Loads both datasets into pandas,
trims whitespace, then:

1. Mean and std of US population 2013-2018: mean 322,069,808, sample std 4,158,441.
2. Best year per `series_id` (year with the largest summed `value`).
3. `PRS30006032` / `Q01` values joined to population per year - the 2018 row lines
   up with the 327,167,439 from the spec.

The notebook reads the local files in `data/` by default; set `USE_S3 = True` to read
from the bucket instead.

## Part 4 - Deploy (CDK)

Needs an AWS account + credentials, the CDK CLI (`npm i -g aws-cdk`), and Python 3.12.
No Docker required - `app.py` assembles each Lambda package into `infra/.build/` at
synth time (the scripts use only the stdlib + the runtime's boto3, and pandas is
downloaded as Linux wheels for the analytics function).

```bash
cd infra
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cdk bootstrap     # first time in an account/region
cdk deploy
```

This stands up the S3 bucket, the daily ingest Lambda, the SQS queue (with a DLQ)
wired to S3 notifications, and the analytics Lambda on the queue.

To see it run end to end, invoke the ingest Lambda once after deploy
(`aws lambda invoke --function-name rearc-quest-ingest /dev/null`). That writes the
population JSON, which enqueues a message and runs the `rearc-quest-analytics` Lambda -
the three reports show up in its CloudWatch log group.

## Published data (live)

The pipeline is deployed and the datasets are published read-only at:

- BLS series: https://rearc-data-quest-sudhir.s3.us-east-1.amazonaws.com/bls/pr/pr.data.0.Current
- Population: https://rearc-data-quest-sudhir.s3.us-east-1.amazonaws.com/population/population.json

All BLS files live under the `bls/pr/` prefix in the same bucket
(`rearc-data-quest-sudhir`). The bucket grants public
`s3:GetObject` via a bucket policy (these are public open datasets); ACLs stay blocked.
`cdk deploy` prints these URLs as stack outputs (`BlsCurrentUrl`, `PopulationUrl`).

## Notes

- The `pr` data has periods Q01-Q04 plus Q05, which is the annual average. Report 2
  sums all periods (the usual reading); the notebook also shows a Q01-Q04-only version.
- The population API only covers ~2013 on, so Population is blank for earlier BLS years
  in Report 3 (left join keeps every series row).
- Change detection uses object size. For byte-exact diffs you'd compare an ETag/checksum.
