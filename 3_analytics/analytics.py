from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import uuid
from datetime import datetime
from pathlib import Path
from typing import Dict, Any, List, Optional

import duckdb
import pandas as pd
import awswrangler as wr

# Correctly import from core.config
sys.path.append(str(Path(__file__).parent.parent))
import core.config as config

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
log = logging.getLogger("MediFlow_Analytics")


QUERIES: Dict[str, str] = {
    "readmission_by_department": """
        SELECT
            department,
            COUNT(*)                                                        AS total_patients,
            SUM(readmitted_30days)                                          AS readmitted_count,
            ROUND(100.0 * SUM(readmitted_30days) / COUNT(*), 2)            AS readmission_rate_pct,
            ROUND(AVG(length_of_stay), 1)                                  AS avg_los_days,
            ROUND(STDDEV(length_of_stay), 1)                               AS stddev_los
        FROM patients
        GROUP BY department
        HAVING COUNT(*) >= 10
        ORDER BY readmission_rate_pct DESC
    """,
    "readmission_by_age_group": """
        SELECT
            CASE
                WHEN age < 30 THEN '18-29'
                WHEN age < 40 THEN '30-39'
                WHEN age < 50 THEN '40-49'
                WHEN age < 60 THEN '50-59'
                WHEN age < 70 THEN '60-69'
                WHEN age < 80 THEN '70-79'
                ELSE '80+'
            END                                                             AS age_group,
            COUNT(*)                                                        AS patient_count,
            ROUND(100.0 * SUM(readmitted_30days) / COUNT(*), 2)            AS readmission_rate_pct,
            ROUND(AVG(length_of_stay), 1)                                  AS avg_los_days
        FROM patients
        GROUP BY age_group
        ORDER BY age_group
    """,
    "high_risk_procedures": """
        SELECT
            procedure_code,
            COUNT(*)                                                        AS case_count,
            SUM(readmitted_30days)                                          AS readmissions,
            ROUND(100.0 * SUM(readmitted_30days) / COUNT(*), 2)            AS readmission_rate_pct,
            ROUND(AVG(length_of_stay), 1)                                  AS avg_los_days
        FROM patients
        GROUP BY procedure_code
        HAVING COUNT(*) >= 5
        ORDER BY readmission_rate_pct DESC
    """,
    "ses_disparity_analysis": """
        SELECT
            CASE
                WHEN socioeconomic_status_index < 0.33  THEN 'Low SES'
                WHEN socioeconomic_status_index < 0.67  THEN 'Mid SES'
                ELSE                                         'High SES'
            END                                                             AS ses_tier,
            COUNT(*)                                                        AS patient_count,
            ROUND(100.0 * SUM(readmitted_30days) / COUNT(*), 2)            AS readmission_rate_pct,
            ROUND(AVG(length_of_stay), 1)                                  AS avg_los_days
        FROM patients
        GROUP BY ses_tier
        ORDER BY ses_tier
    """,
    "monthly_admission_trend": """
        SELECT
            admission_year,
            admission_month,
            COUNT(*)                                                        AS admissions,
            SUM(readmitted_30days)                                          AS readmissions,
            ROUND(100.0 * SUM(readmitted_30days) / COUNT(*), 2)            AS readmission_rate_pct
        FROM patients
        GROUP BY admission_year, admission_month
        ORDER BY admission_year, admission_month
    """,
    "diagnosis_los_summary": """
        SELECT
            primary_icd10,
            primary_icd10_name,
            COUNT(*)                                                        AS patient_count,
            ROUND(AVG(length_of_stay), 1)                                  AS avg_los_days,
            ROUND(100.0 * SUM(readmitted_30days) / COUNT(*), 2)            AS readmission_rate_pct
        FROM patients
        GROUP BY primary_icd10, primary_icd10_name
        HAVING COUNT(*) >= 5
        ORDER BY avg_los_days DESC
    """,
    "geographic_hotspots": """
        SELECT
            zip_code_3digit,
            COUNT(*)                                                        AS patient_count,
            ROUND(100.0 * SUM(readmitted_30days) / COUNT(*), 2)            AS readmission_rate_pct
        FROM patients
        GROUP BY zip_code_3digit
        HAVING COUNT(*) >= 5
        ORDER BY readmission_rate_pct DESC
        LIMIT 20
    """,
    "overall_kpis": """
        SELECT
            COUNT(*)                                                        AS total_patients,
            ROUND(100.0 * SUM(readmitted_30days) / COUNT(*), 2)            AS readmission_rate_pct,
            ROUND(AVG(length_of_stay), 1)                                  AS avg_los_days,
            ROUND(AVG(age), 1)                                             AS avg_age,
            COUNT(DISTINCT department)                                      AS departments,
            COUNT(DISTINCT primary_icd10)                                  AS unique_diagnoses
        FROM patients
    """,
}


def run_analytics(curated_dir: str, results_dir: str) -> Dict[str, pd.DataFrame]:
    """Executes clinical analytics suite using DuckDB.

    Args:
        curated_dir: Path to de-identified Parquet data.
        results_dir: Target for CSV analytics outputs.

    Returns:
        A dictionary mapping query names to result dataframes.
    """
    run_id = datetime.utcnow().strftime("%Y%m%dT%H%M%S") + "_" + str(uuid.uuid4())[:8]
    log.info("Analytics run initialized: %s", run_id)

    if not str(results_dir).startswith("s3://"):
        Path(results_dir).mkdir(parents=True, exist_ok=True)
        
    conn = duckdb.connect(":memory:")

    # 1. Load data into DuckDB
    if str(curated_dir).startswith("s3://"):
        log.info("Loading cloud-native dataset: %s", curated_dir)
        df = wr.s3.read_parquet(path=curated_dir, dataset=True)
        conn.register("patients", df)
    else:
        log.info("Loading local partitioned dataset: %s", curated_dir)
        parquet_glob = str(Path(curated_dir) / "**" / "*.parquet")
        conn.execute(f"CREATE TABLE patients AS SELECT * FROM read_parquet('{parquet_glob}', hive_partitioning=true)")

    row_count = conn.execute("SELECT COUNT(*) FROM patients").fetchone()[0]
    log.info("Loaded %d records for processing.", row_count)

    if row_count == 0:
        log.error("Execution Aborted: No data found in curated zone.")
        return {}

    results = {}
    for query_name, sql in QUERIES.items():
        df_res = conn.execute(sql).df()
        out_file = f"{query_name}.csv"
        
        if str(results_dir).startswith("s3://"):
            target = f"{results_dir.rstrip('/')}/{out_file}"
            wr.s3.to_csv(df_res, target, index=False)
        else:
            target = Path(results_dir) / out_file
            df_res.to_csv(target, index=False)
            
        results[query_name] = df_res
        log.info("  Executed: %s -> %s", query_name, target)

    # 2. Lineage Auditing
    lineage = {
        "run_id": run_id,
        "timestamp_utc": datetime.utcnow().isoformat(),
        "source": str(curated_dir),
        "source_row_count": int(row_count),
        "output_dir": str(results_dir)
    }
    
    if not str(results_dir).startswith("s3://"):
        with open(Path(results_dir) / f"lineage_{run_id}.json", "w") as f:
            json.dump(lineage, f, indent=2)

    conn.close()
    log.info("Analytics engine finalized execution.")
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="MediFlow Cloud Professional Analytics Engine")
    parser.add_argument("--curated", default=config.get_path("curated"))
    parser.add_argument("--results", default=config.get_path("results"))
    args = parser.parse_args()
    
    run_analytics(args.curated, args.results)
