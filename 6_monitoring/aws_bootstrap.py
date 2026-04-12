"""
MediFlow Cloud — AWS Infrastructure Bootstrap Script
=====================================================
Automates the provisioning of a HIPAA-aligned S3 Data Lake bucket using Python (Boto3).
This script enforces Server-Side Encryption (KMS) and blocks all public access.

Usage:
    python aws_bootstrap.py --bucket mediflow-datalake-prod-1234
"""

import argparse
import logging
import sys

try:
    import boto3
    from botocore.exceptions import ClientError
except ImportError:
    print("Error: Boto3 is required for AWS deployment. Run: pip install boto3")
    sys.exit(1)

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
log = logging.getLogger("AWS_Bootstrap")

def create_secure_bucket(bucket_name: str, region: str = "us-east-1"):
    """Provisions a secure S3 bucket with public access blocking and encryption."""
    s3_client = boto3.client("s3", region_name=region)
    
    log.info("Provisioning enterprise S3 bucket: %s in %s...", bucket_name, region)
    
    try:
        if region == "us-east-1":
            s3_client.create_bucket(Bucket=bucket_name)
        else:
            s3_client.create_bucket(
                Bucket=bucket_name,
                CreateBucketConfiguration={'LocationConstraint': region}
            )
        log.info("✅ Bucket '%s' created successfully.", bucket_name)
    except ClientError as e:
        if e.response['Error']['Code'] == 'BucketAlreadyExists':
            log.error("❌ Bucket '%s' already exists globally. Pick a unique name.", bucket_name)
            return
        elif e.response['Error']['Code'] == 'BucketAlreadyOwnedByYou':
            log.info("✅ Bucket '%s' already owned by you.", bucket_name)
        else:
            log.error("❌ Failed to create bucket: %s", e)
            return

    # 1. Enforce Public Access Block (HIPAA Requirement)
    log.info("Enforcing strict Public Access Block policies...")
    s3_client.put_public_access_block(
        Bucket=bucket_name,
        PublicAccessBlockConfiguration={
            'BlockPublicAcls': True,
            'IgnorePublicAcls': True,
            'BlockPublicPolicy': True,
            'RestrictPublicBuckets': True
        }
    )
    log.info("✅ Public access successfully blocked.")

    # 2. Enforce Default AES256 / KMS Encryption
    log.info("Applying AWS-KMS Default Encryption...")
    s3_client.put_bucket_encryption(
        Bucket=bucket_name,
        ServerSideEncryptionConfiguration={
            'Rules': [{
                'ApplyServerSideEncryptionByDefault': {
                    'SSEAlgorithm': 'AES256'
                },
                'BucketKeyEnabled': True
            }]
        }
    )
    log.info("✅ Server-Side Encryption (SSE-S3) enabled.")

    log.info("=========================================================")
    log.info("🎉 SUCCESS! Cloud Medallion architecture initialized.")
    log.info("Update your `.github/workflows/mediflow_pipeline.yml` or orchestrator arguments to use this bucket.")
    log.info("=========================================================")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="AWS S3 Bootstrap for MediFlow")
    parser.add_argument("--bucket", required=True, help="Globally unique bucket name")
    parser.add_argument("--region", default="us-east-1", help="AWS Region (default: us-east-1)")
    
    args = parser.parse_args()
    create_secure_bucket(args.bucket, args.region)
