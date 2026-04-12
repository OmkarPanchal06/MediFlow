# Phase 5: Managed Cloud Setup Guide

To stop running the project locally and have it run automatically, follow these steps:

### 1. Initialize Git & GitHub
If you haven't already:
```bash
git init
git add .
git commit -m "Initialize MediFlow Cloud v2.0"
git remote add origin https://github.com/YOUR_USERNAME/mediflow-cloud.git
git push -u origin main
```

### 2. Set Up GitHub Secrets
Go to your GitHub repository: **Settings > Secrets and variables > Actions**. Add the following **New repository secrets**:

| Secret Name | Description |
| :--- | :--- |
| `AWS_ACCESS_KEY_ID` | Your AWS IAM Access Key. |
| `AWS_SECRET_ACCESS_KEY` | Your AWS IAM Secret Key. |
| `MEDIFLOW_HMAC_SECRET` | A random 32-character string for healthcare de-identification. |

### 3. Pipeline Execution
The pipeline is defined in `.github/workflows/mediflow_pipeline.yml`. It will now:
- Run **daily at 12:00 AM UTC**.
- Run on every **code push**.
- Can be triggered **manually** from the "Actions" tab.

### 4. Dash App Hosting (Cloud)
To host the dashboard permanently for free ($0):
1. Create a "New Space" on **Hugging Face** (Select "Docker" SDK).
2. Connect your GitHub repository.
3. Add `AWS_ACCESS_KEY_ID` and `AWS_SECRET_ACCESS_KEY` to the space's **Settings > Variables and secrets**.
4. The Space will automatically build using our `deployment/Dockerfile` and remain "Always On".

### 5. S3 Bucket Structure
The pipeline will automatically create and manage the following folders in your target bucket (`mediflow-datalake-prod`):
- `raw/`: Historic raw synthetic data.
- `curated/`: Hive-partitioned de-identified Parquet files.
- `results/`: CSV files consumed by the Dashboard/API.
- `audit/`: Lineage logs for compliance tracking.
