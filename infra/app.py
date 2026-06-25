#!/usr/bin/env python3
"""CDK entrypoint.

Assembles each Lambda's deployment package into infra/.build/ before synth, so we
don't need Docker:

- ingest: handler + the part1/part2 modules. No third-party deps (urllib stdlib +
  boto3 from the runtime).
- analytics: handler + pandas, downloaded as Linux/py3.12 wheels so they run on
  Lambda regardless of the OS we build on. (boto3 comes from the runtime.)
"""
import os
import shutil
import subprocess
import sys

import aws_cdk as cdk

from pipeline_stack import PipelineStack

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
BUILD = os.path.join(HERE, ".build")

LAMBDA_PYTHON = "3.12"


def reset(path):
    shutil.rmtree(path, ignore_errors=True)
    os.makedirs(path, exist_ok=True)
    return path


def build_ingest():
    dst = reset(os.path.join(BUILD, "ingest"))
    shutil.copy(os.path.join(HERE, "lambdas", "ingest", "handler.py"), dst)
    for module in ("part1_bls_sync.py", "part2_population_api.py"):
        shutil.copy(os.path.join(ROOT, module), dst)


def build_analytics():
    dst = reset(os.path.join(BUILD, "analytics"))
    shutil.copy(os.path.join(HERE, "lambdas", "analytics", "handler.py"), dst)
    subprocess.run(
        [
            sys.executable, "-m", "pip", "install",
            "--target", dst,
            "--platform", "manylinux2014_x86_64",
            "--implementation", "cp",
            "--python-version", LAMBDA_PYTHON,
            "--only-binary=:all:",
            "pandas",
        ],
        check=True,
    )


build_ingest()
build_analytics()

app = cdk.App()
PipelineStack(
    app,
    "RearcDataQuestPipeline",
    contact_email=os.environ.get("CONTACT_EMAIL", "sudhirsawarbandhe@gmail.com"),
    env=cdk.Environment(
        account=os.environ.get("CDK_DEFAULT_ACCOUNT"),
        region=os.environ.get("CDK_DEFAULT_REGION", "us-east-1"),
    ),
)
app.synth()
