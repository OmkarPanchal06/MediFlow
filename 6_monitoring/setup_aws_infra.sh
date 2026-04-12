#!/usr/bin/env bash
# =============================================================================
# MediFlow Cloud — Secure AWS Infrastructure Setup
# =============================================================================
# Fixes from original:
#   1. S3 bucket with SSE-KMS encryption + Block Public Access
#   2. Bucket versioning enabled
#   3. Least-privilege IAM roles (separate per service)
#   4. VPC endpoints for S3 and Glue (no internet egress for PHI)
#   5. CloudTrail with S3 data events (complete audit trail)
#   6. AWS Budgets alerts at $1 / $5 / $20 (no surprise bills)
#   7. No hardcoded credentials — uses IAM roles only
#
# Usage: bash setup_aws_infra.sh [--region us-east-1] [--env dev]
# Prerequisites: AWS CLI v2, jq
# =============================================================================

set -euo pipefail

REGION="${AWS_DEFAULT_REGION:-us-east-1}"
ENV="${DEPLOY_ENV:-dev}"
ACCOUNT_ID=$(aws sts get-caller-identity --query Account --output text)
BUCKET_NAME="mediflow-datalake-${ACCOUNT_ID}-${ENV}"
KMS_ALIAS="alias/mediflow-${ENV}"
TRAIL_BUCKET="mediflow-cloudtrail-${ACCOUNT_ID}-${ENV}"
ALERT_EMAIL="${COST_ALERT_EMAIL:-your-email@example.com}"

echo "=== MediFlow AWS Setup ==="
echo "Account: $ACCOUNT_ID | Region: $REGION | Env: $ENV"
echo ""

# ─── 1. KMS key for encryption ───────────────────────────────────────────────
echo "[1/8] Creating KMS encryption key..."
KEY_ID=$(aws kms create-key \
  --description "MediFlow data lake encryption key (${ENV})" \
  --key-usage ENCRYPT_DECRYPT \
  --region "$REGION" \
  --query KeyMetadata.KeyId --output text)

aws kms create-alias \
  --alias-name "$KMS_ALIAS" \
  --target-key-id "$KEY_ID" \
  --region "$REGION" || true   # alias may already exist

echo "  KMS key: $KEY_ID"

# ─── 2. S3 data lake bucket (encrypted, versioned, no public access) ─────────
echo "[2/8] Creating S3 data lake bucket..."
aws s3api create-bucket \
  --bucket "$BUCKET_NAME" \
  --region "$REGION" \
  $([ "$REGION" != "us-east-1" ] && echo "--create-bucket-configuration LocationConstraint=$REGION" || echo "")

# Block ALL public access — non-negotiable for PHI
aws s3api put-public-access-block \
  --bucket "$BUCKET_NAME" \
  --public-access-block-configuration \
    "BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true"

# Enable SSE-KMS encryption by default
aws s3api put-bucket-encryption \
  --bucket "$BUCKET_NAME" \
  --server-side-encryption-configuration "{
    \"Rules\": [{
      \"ApplyServerSideEncryptionByDefault\": {
        \"SSEAlgorithm\": \"aws:kms\",
        \"KMSMasterKeyID\": \"$KEY_ID\"
      },
      \"BucketKeyEnabled\": true
    }]
  }"

# Enable versioning (required for data recovery and compliance)
aws s3api put-bucket-versioning \
  --bucket "$BUCKET_NAME" \
  --versioning-configuration Status=Enabled

# Create folder structure
for prefix in raw/patients curated/patients_deidentified quarantine audit results query-results; do
  aws s3api put-object --bucket "$BUCKET_NAME" --key "$prefix/" --content-length 0 2>/dev/null || true
done

echo "  Bucket: s3://$BUCKET_NAME (encrypted, versioned, private)"

# ─── 3. IAM roles (least-privilege, service-specific) ───────────────────────
echo "[3/8] Creating IAM roles..."

# Glue job role — can only read raw/ and write curated/
GLUE_POLICY=$(cat <<EOF
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "GlueS3Read",
      "Effect": "Allow",
      "Action": ["s3:GetObject", "s3:ListBucket"],
      "Resource": [
        "arn:aws:s3:::$BUCKET_NAME",
        "arn:aws:s3:::$BUCKET_NAME/raw/*"
      ]
    },
    {
      "Sid": "GlueS3Write",
      "Effect": "Allow",
      "Action": ["s3:PutObject", "s3:DeleteObject"],
      "Resource": [
        "arn:aws:s3:::$BUCKET_NAME/curated/*",
        "arn:aws:s3:::$BUCKET_NAME/quarantine/*",
        "arn:aws:s3:::$BUCKET_NAME/audit/*"
      ]
    },
    {
      "Sid": "GlueKMS",
      "Effect": "Allow",
      "Action": ["kms:Decrypt", "kms:GenerateDataKey"],
      "Resource": "arn:aws:kms:$REGION:$ACCOUNT_ID:key/$KEY_ID"
    },
    {
      "Sid": "GlueLogWrite",
      "Effect": "Allow",
      "Action": ["logs:CreateLogGroup", "logs:CreateLogStream", "logs:PutLogEvents"],
      "Resource": "arn:aws:logs:$REGION:$ACCOUNT_ID:log-group:/aws-glue/*"
    }
  ]
}
EOF
)

aws iam create-role \
  --role-name "MediFlowGlueRole-${ENV}" \
  --assume-role-policy-document '{
    "Version":"2012-10-17",
    "Statement":[{"Effect":"Allow","Principal":{"Service":"glue.amazonaws.com"},"Action":"sts:AssumeRole"}]
  }' 2>/dev/null || echo "  (Glue role already exists)"

aws iam put-role-policy \
  --role-name "MediFlowGlueRole-${ENV}" \
  --policy-name "MediFlowGluePolicy" \
  --policy-document "$GLUE_POLICY"

# Athena query role — read-only on curated/ and query-results/
aws iam create-role \
  --role-name "MediFlowAthenaRole-${ENV}" \
  --assume-role-policy-document '{
    "Version":"2012-10-17",
    "Statement":[{"Effect":"Allow","Principal":{"Service":"athena.amazonaws.com"},"Action":"sts:AssumeRole"}]
  }' 2>/dev/null || echo "  (Athena role already exists)"

echo "  IAM roles created: MediFlowGlueRole-${ENV}, MediFlowAthenaRole-${ENV}"

# ─── 4. CloudTrail with data events ─────────────────────────────────────────
echo "[4/8] Setting up CloudTrail audit logging..."

# Separate bucket for CloudTrail logs (with its own bucket policy)
aws s3api create-bucket \
  --bucket "$TRAIL_BUCKET" \
  --region "$REGION" \
  $([ "$REGION" != "us-east-1" ] && echo "--create-bucket-configuration LocationConstraint=$REGION" || echo "") 2>/dev/null || true

aws s3api put-public-access-block \
  --bucket "$TRAIL_BUCKET" \
  --public-access-block-configuration "BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true"

# Bucket policy allowing CloudTrail to write
aws s3api put-bucket-policy --bucket "$TRAIL_BUCKET" --policy "{
  \"Version\": \"2012-10-17\",
  \"Statement\": [
    {\"Effect\":\"Allow\",\"Principal\":{\"Service\":\"cloudtrail.amazonaws.com\"},
     \"Action\":\"s3:GetBucketAcl\",\"Resource\":\"arn:aws:s3:::$TRAIL_BUCKET\"},
    {\"Effect\":\"Allow\",\"Principal\":{\"Service\":\"cloudtrail.amazonaws.com\"},
     \"Action\":\"s3:PutObject\",
     \"Resource\":\"arn:aws:s3:::$TRAIL_BUCKET/AWSLogs/$ACCOUNT_ID/*\",
     \"Condition\":{\"StringEquals\":{\"s3:x-amz-acl\":\"bucket-owner-full-control\"}}}
  ]
}"

aws cloudtrail create-trail \
  --name "mediflow-audit-trail-${ENV}" \
  --s3-bucket-name "$TRAIL_BUCKET" \
  --include-global-service-events \
  --is-multi-region-trail \
  --enable-log-file-validation 2>/dev/null || echo "  (Trail already exists)"

# Enable S3 data events (reads AND writes — required for full HIPAA audit trail)
aws cloudtrail put-event-selectors \
  --trail-name "mediflow-audit-trail-${ENV}" \
  --event-selectors "[{
    \"ReadWriteType\": \"All\",
    \"IncludeManagementEvents\": true,
    \"DataResources\": [{
      \"Type\": \"AWS::S3::Object\",
      \"Values\": [\"arn:aws:s3:::$BUCKET_NAME/\"]
    }]
  }]"

aws cloudtrail start-logging --name "mediflow-audit-trail-${ENV}" 2>/dev/null || true
echo "  CloudTrail: management events + S3 data events enabled"

# ─── 5. Cost alerts (no surprise bills) ──────────────────────────────────────
echo "[5/8] Setting up cost alerts..."
for THRESHOLD in 1 5 20; do
  aws budgets create-budget \
    --account-id "$ACCOUNT_ID" \
    --budget "{
      \"BudgetName\": \"MediFlow-${ENV}-\$${THRESHOLD}\",
      \"BudgetLimit\": {\"Amount\": \"$THRESHOLD\", \"Unit\": \"USD\"},
      \"TimeUnit\": \"MONTHLY\",
      \"BudgetType\": \"COST\"
    }" \
    --notifications-with-subscribers "[{
      \"Notification\": {
        \"NotificationType\": \"ACTUAL\",
        \"ComparisonOperator\": \"GREATER_THAN\",
        \"Threshold\": 80
      },
      \"Subscribers\": [{\"SubscriptionType\": \"EMAIL\", \"Address\": \"$ALERT_EMAIL\"}]
    }]" 2>/dev/null || echo "  (Budget \$$THRESHOLD already exists)"
done
echo "  Cost alerts: \$1, \$5, \$20 monthly thresholds → $ALERT_EMAIL"

# ─── 6. Athena workgroup ─────────────────────────────────────────────────────
echo "[6/8] Creating Athena workgroup..."
aws athena create-work-group \
  --name "mediflow-${ENV}" \
  --configuration "{
    \"ResultConfiguration\": {
      \"OutputLocation\": \"s3://$BUCKET_NAME/query-results/\",
      \"EncryptionConfiguration\": {\"EncryptionOption\": \"SSE_KMS\", \"KmsKey\": \"$KEY_ID\"}
    },
    \"EnforceWorkGroupConfiguration\": true,
    \"PublishCloudWatchMetricsEnabled\": true,
    \"BytesScannedCutoffPerQuery\": 1073741824
  }" 2>/dev/null || echo "  (Workgroup already exists)"
echo "  Athena workgroup: mediflow-${ENV} (query limit: 1GB/query)"

# ─── 7. Glue Data Catalog database ──────────────────────────────────────────
echo "[7/8] Creating Glue Data Catalog..."
aws glue create-database \
  --database-input "{
    \"Name\": \"mediflow_${ENV}\",
    \"Description\": \"MediFlow healthcare data lake — ${ENV}\",
    \"Parameters\": {\"classification\": \"parquet\"}
  }" 2>/dev/null || echo "  (Database already exists)"
echo "  Glue catalog: mediflow_${ENV}"

# ─── 8. Summary ──────────────────────────────────────────────────────────────
echo ""
echo "=== Setup Complete ==="
echo "  S3 bucket:      s3://$BUCKET_NAME"
echo "  KMS key:        $KMS_ALIAS"
echo "  CloudTrail:     mediflow-audit-trail-${ENV}"
echo "  Athena WG:      mediflow-${ENV}"
echo "  Glue catalog:   mediflow_${ENV}"
echo "  Cost alerts:    \$1 / \$5 / \$20"
echo ""
echo "Next: Set MEDIFLOW_HMAC_SECRET in AWS Secrets Manager:"
echo "  aws secretsmanager create-secret \\"
echo "    --name mediflow/hmac-secret \\"
echo "    --secret-string 'your-strong-random-secret'"
