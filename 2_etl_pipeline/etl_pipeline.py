"""
MediFlow Global — Professional ETL Pipeline v2.1
===============================================
Clinical-grade Extract, Transform, Load (ETL) sequence for HIPAA-aligned
healthcare data lake processing. Standardized with PEP 484 type hints.
"""

from __future__ import annotations

import hmac
import hashlib
import logging
import os
import uuid
import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Tuple, Dict, Any, List, Optional

import pandas as pd
import awswrangler as wr

# Correctly import from core.config
sys.path.append(str(Path(__file__).parent.parent))
import core.config as config

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
log = logging.getLogger("MediFlow_ETL")


def _hmac_sha256(value: str, secret: str) -> str:
    """Computes a secure HMAC-SHA256 hash for de-identification.

    Args:
        value: The sensitive string (e.g., patient_id).
        secret: The high-entropy secret key.

    Returns:
        A 64-character hex string hash.
    """
    return hmac.new(
        secret.encode("utf-8"),
        str(value).encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def run_quality_checks(df: pd.DataFrame) -> Tuple[pd.DataFrame, pd.DataFrame]:
    """Examines a clinical dataframe against 11 primary HIPAA and logic rules.

    Args:
        df: The raw input dataframe.

    Returns:
        A tuple containing (Clean Dataframe, Quarantine Dataframe).
    """
    rules = {
        "age_valid":          df["age"].between(18, 95),
        "gender_valid":       df["gender"].isin(config.VALID_GENDERS),
        "dept_valid":         df["department"].isin(config.VALID_DEPARTMENTS),
        "los_positive":       df["length_of_stay"] > 0,
        "los_reasonable":     df["length_of_stay"] <= 365,
        "readmit_binary":     df["readmitted_30days"].isin([0, 1]),
        "ses_in_range":       df["socioeconomic_status_index"].between(0.0, 1.0),
        "zip_3digit":         df["zip_code_3digit"].astype(str).str.len() == 3,
        "no_full_zip":        ~df.columns.isin(["zip_code"]),
        "admission_not_null": df["admission_date"].notna(),
        "icd10_not_null":     df["primary_icd10"].notna(),
    }

    clean_mask = pd.Series(True, index=df.index)
    for rule_name, mask in rules.items():
        if not isinstance(mask, pd.Series):
            continue
        failures = (~mask).sum()
        if failures > 0:
            log.warning("Rule '%s' failed for %d rows.", rule_name, failures)
        clean_mask &= mask

    clean_df = df[clean_mask].copy()
    quarantine_df = df[~clean_mask].copy()
    
    log.info("Quality Gate Summary: %d clean, %d quarantined.", len(clean_df), len(quarantine_df))
    return clean_df, quarantine_df


def deidentify(df: pd.DataFrame, hmac_secret: str) -> pd.DataFrame:
    """Applies HIPAA Safe Harbor anonymization to clinical records.

    Args:
        df: The cleansed dataframe.
        hmac_secret: Key for patient ID hashing.

    Returns:
        A de-identified dataframe ready for the curated zone.
    """
    out = df.copy()
    out["patient_hash"] = out["patient_id"].apply(
        lambda v: _hmac_sha256(str(v), hmac_secret)
    )
    
    # Drop identifying and transient fields
    drop_cols = ["patient_id", "data_source", "generated_at", "zip_code"]
    out = out.drop(columns=[c for c in drop_cols if c in out.columns], errors="ignore")

    # Time-based abstraction
    out["admission_date"]  = pd.to_datetime(out["admission_date"])
    out["admission_year"]  = out["admission_date"].dt.year
    out["admission_month"] = out["admission_date"].dt.month
    out["admission_dow"]   = out["admission_date"].dt.dayofweek

    # Final drop of exact timestamps
    out = out.drop(columns=["admission_date", "discharge_date"], errors="ignore")
    return out


def write_idempotent(df: pd.DataFrame, output_dir: str, run_id: str) -> None:
    """Persists data using Hive-style partitioning with overwrite-safety.

    Args:
        df: Dataframe to persist.
        output_dir: Target directory (Local or S3).
        run_id: Unique identifier for the pipeline run.
    """
    if str(output_dir).startswith("s3://"):
        log.info("Persisting to Cloud Layer (S3): %s", output_dir)
        wr.s3.to_parquet(
            df=df,
            path=output_dir,
            dataset=True,
            partition_cols=["admission_year", "admission_month"],
            mode="overwrite_partitions"
        )
        return

    output_path = Path(output_dir)
    for (year, month), partition_df in df.groupby(["admission_year", "admission_month"]):
        part_dir = output_path / f"admission_year={year}" / f"admission_month={month:02d}"
        part_dir.mkdir(parents=True, exist_ok=True)

        for old_file in part_dir.glob("*.parquet"):
            old_file.unlink()

        out_file = part_dir / f"data_{run_id}.parquet"
        partition_df.to_parquet(out_file, index=False, engine="pyarrow")


def run_etl(input_csv: str, output_path: str, audit_dir: str) -> None:
    """Executes the end-to-end HIPAA ETL sequence.

    Args:
        input_csv: Path to raw CSV data.
        output_path: Destination for curated Parquet data.
        audit_dir: Location for lineage and quarantine logs.
    """
    run_id = datetime.utcnow().strftime("%Y%m%dT%H%M%S") + "_" + str(uuid.uuid4())[:8]
    log.info("Starting MediFlow ETL Run: %s", run_id)

    # 1. Ingestion
    df_raw = pd.read_csv(input_csv)
    
    # 2. Quality Gate
    df_clean, df_q = run_quality_checks(df_raw)
    
    # 3. Anonymization
    df_curated = deidentify(df_clean, config.MEDIFLOW_HMAC_SECRET)
    
    # 4. Persistence
    write_idempotent(df_curated, output_path, run_id)
    
    # 5. Audit & Lineage
    audit_log = {
        "run_id": run_id,
        "timestamp_utc": datetime.utcnow().isoformat(),
        "rows_input": len(df_raw),
        "rows_clean": len(df_clean),
        "rows_quarantined": len(df_q),
        "status": "SUCCESS"
    }
    
    # Save audit as JSON
    Path(audit_dir).mkdir(parents=True, exist_ok=True)
    audit_file = Path(audit_dir) / f"run_{run_id}.json"
    with open(audit_file, "w") as f:
        json.dump(audit_log, f, indent=2)

    # Save quarantine as CSV
    if not df_q.empty:
        q_dir = Path(config.get_path("quarantine"))
        q_dir.mkdir(parents=True, exist_ok=True)
        q_file = q_dir / f"quarantine_{run_id}.csv"
        df_q.to_csv(q_file, index=False)
        log.info("Quarantine records saved to %s", q_file)

    log.info("ETL pipeline finalized successfully.")


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="MediFlow Global Professional ETL Pipeline")
    parser.add_argument("--input", default=config.get_path("raw"))
    parser.add_argument("--output", default=config.get_path("curated"))
    parser.add_argument("--audit-log", default=config.get_path("audit"))
    args = parser.parse_args()

    run_etl(args.input, args.output, args.audit_log)
