# MediFlow Cloud: $0 Cost Breakdown

This project is engineered to run entirely within the AWS Free Tier (Year 1) and local open-source resources.

| Service | Free Tier Limit | Estimated Usage | Monthly Cost |
| :--- | :--- | :--- | :--- |
| **S3 Storage** | 5 GB (12 months) | < 10 MB | $0.00 |
| **Athena Queries** | 1 TB scanned / mo | < 1 MB | $0.00 |
| **AWS Glue** | 1M DPU-seconds / mo | ~1,000 DPU-sec | $0.00 |
| **AWS Budgets** | 2 budgets free | 1 budget | $0.00 |
| **KMS** | 20,000 req / mo | < 1,000 req | $0.00 |
| **Local DuckDB** | Unlimited | Laptop CPU | $0.00 |
| **Plotly Dash** | Unlimited | localhost | $0.00 |
| **TOTAL** | | | **$0.00** |

### Post-Free Tier Projections (After Month 12)
- **S3**: $0.023 per GB/month.
- **Athena**: $5.00 per TB scanned.
- **Glue**: $0.44 per DPU-Hour (billed per second).

*Optimized Partitioning (Year/Month) ensures Athena scans only the minimum data required, keeping post-free-tier costs below $0.50/month for this scale.*
