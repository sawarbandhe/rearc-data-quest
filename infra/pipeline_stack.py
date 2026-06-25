"""Data pipeline stack.

EventBridge runs the ingest Lambda daily (Parts 1+2). When the population JSON is
written to S3 it sends a notification to SQS, which triggers the analytics Lambda
(Part 3). The Lambda packages are pre-assembled into infra/.build by app.py, so no
Docker is needed for cdk deploy.
"""
from aws_cdk import CfnOutput, Duration, RemovalPolicy, Stack
from aws_cdk import aws_events as events
from aws_cdk import aws_events_targets as targets
from aws_cdk import aws_iam as iam
from aws_cdk import aws_lambda as _lambda
from aws_cdk import aws_lambda_event_sources as event_sources
from aws_cdk import aws_s3 as s3
from aws_cdk import aws_s3_notifications as s3n
from aws_cdk import aws_sqs as sqs
from constructs import Construct

BLS_PREFIX = "bls/pr/"
BLS_CURRENT_KEY = "bls/pr/pr.data.0.Current"
POPULATION_KEY = "population/population.json"


class PipelineStack(Stack):
    def __init__(self, scope: Construct, construct_id: str,
                 contact_email: str = "sudhirsawarbandhe@gmail.com",
                 bucket_name: str = "rearc-data-quest-sudhir", **kwargs):
        super().__init__(scope, construct_id, **kwargs)

        # The BLS and population datasets are public open data, so we publish them
        # read-only. ACLs stay blocked; public read is granted via a bucket policy.
        bucket = s3.Bucket(
            self, "DataBucket",
            bucket_name=bucket_name,  # S3 names are global; change if this is taken
            removal_policy=RemovalPolicy.DESTROY,
            auto_delete_objects=True,
            block_public_access=s3.BlockPublicAccess(
                block_public_acls=True,
                ignore_public_acls=True,
                block_public_policy=False,
                restrict_public_buckets=False,
            ),
            encryption=s3.BucketEncryption.S3_MANAGED,
            enforce_ssl=True,
        )
        bucket.add_to_resource_policy(iam.PolicyStatement(
            actions=["s3:GetObject"],
            resources=[bucket.arn_for_objects("*")],
            principals=[iam.AnyPrincipal()],
        ))

        ingest_fn = _lambda.Function(
            self, "IngestFunction",
            function_name="rearc-quest-ingest",
            runtime=_lambda.Runtime.PYTHON_3_12,
            handler="handler.handler",
            code=_lambda.Code.from_asset(".build/ingest"),
            timeout=Duration.minutes(5),
            memory_size=512,
            environment={
                "BUCKET_NAME": bucket.bucket_name,
                "BLS_PREFIX": BLS_PREFIX,
                "POPULATION_KEY": POPULATION_KEY,
                "CONTACT_EMAIL": contact_email,
            },
        )
        bucket.grant_read_write(ingest_fn)

        events.Rule(
            self, "DailyIngestSchedule",
            schedule=events.Schedule.rate(Duration.days(1)),
            targets=[targets.LambdaFunction(ingest_fn)],
        )

        dlq = sqs.Queue(self, "AnalyticsDLQ", queue_name="rearc-quest-analytics-dlq",
                        retention_period=Duration.days(14))
        queue = sqs.Queue(
            self, "AnalyticsQueue",
            queue_name="rearc-quest-analytics-queue",
            visibility_timeout=Duration.minutes(6),  # must exceed the consumer's timeout
            dead_letter_queue=sqs.DeadLetterQueue(max_receive_count=3, queue=dlq),
        )

        bucket.add_event_notification(
            s3.EventType.OBJECT_CREATED,
            s3n.SqsDestination(queue),
            s3.NotificationKeyFilter(prefix="population/", suffix=".json"),
        )

        analytics_fn = _lambda.Function(
            self, "AnalyticsFunction",
            function_name="rearc-quest-analytics",
            runtime=_lambda.Runtime.PYTHON_3_12,
            handler="handler.handler",
            code=_lambda.Code.from_asset(".build/analytics"),
            timeout=Duration.minutes(5),
            memory_size=1024,
            environment={
                "BUCKET_NAME": bucket.bucket_name,
                "BLS_KEY": BLS_CURRENT_KEY,
                "POPULATION_KEY": POPULATION_KEY,
            },
        )
        bucket.grant_read(analytics_fn)
        analytics_fn.add_event_source(event_sources.SqsEventSource(queue, batch_size=1))

        base_url = f"https://{bucket.bucket_regional_domain_name}"
        CfnOutput(self, "BucketName", value=bucket.bucket_name)
        CfnOutput(self, "BlsCurrentUrl", value=f"{base_url}/{BLS_CURRENT_KEY}")
        CfnOutput(self, "PopulationUrl", value=f"{base_url}/{POPULATION_KEY}")
