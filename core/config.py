"""
MediFlow Cloud — Global Configuration
====================================
Centralized management for paths, environment variables, and cloud settings.
Ensures consistency across local, CI, and production environments.
"""

import os
from pathlib import Path
from typing import Dict

# ─── Base Paths ──────────────────────────────────────────────────────────────
BASE_DIR = Path(__file__).parent.parent.absolute()

# ─── Data Zones (Medallion Architecture) ──────────────────────────────────────
DIR_RAW = BASE_DIR / "data/raw"
DIR_CURATED_LOCAL = BASE_DIR / "data/curated/patients_deidentified"
DIR_RESULTS_LOCAL = BASE_DIR / "data/results"
DIR_AUDIT_LOCAL = BASE_DIR / "data/audit"
DIR_QUARANTINE_LOCAL = BASE_DIR / "data/quarantine"
DIR_LOGS = BASE_DIR / "data/logs"

# ─── External / Cloud Configuration ───────────────────────────────────────────
S3_BUCKET = os.environ.get("MEDIFLOW_S3_BUCKET", "mediflow-datalake-prod")
MEDIFLOW_HMAC_SECRET = os.environ.get("MEDIFLOW_HMAC_SECRET", "change-me-in-production")

# ─── Validation Sets ──────────────────────────────────────────────────────────
VALID_DEPARTMENTS = {
    "Cardiology", "Neurology", "Orthopedics", "Pulmonology",
    "Nephrology", "Oncology", "General Medicine", "Emergency",
}

VALID_GENDERS = {"M", "F"}

# ─── Clinical Constants ───────────────────────────────────────────────────────
EXPECTED_COLUMNS: Dict[str, str] = {
    "patient_id":                  "object",
    "age":                         "int64",
    "gender":                      "object",
    "department":                  "object",
    "primary_icd10":               "object",
    "primary_icd10_name":          "object",
    "comorbidities":               "object",
    "procedure_code":              "object",
    "admission_date":              "object",
    "discharge_date":              "object",
    "length_of_stay":              "int64",
    "readmitted_30days":           "int64",
    "zip_code_3digit":             "object",
    "socioeconomic_status_index":  "float64",
}

def get_path(zone: str, is_cloud: bool = False) -> str:
    """Helper to resolve paths based on environment."""
    if not is_cloud:
        mapping = {
            "raw": str(DIR_RAW),
            "curated": str(DIR_CURATED_LOCAL),
            "results": str(DIR_RESULTS_LOCAL),
            "audit": str(DIR_AUDIT_LOCAL),
            "quarantine": str(DIR_QUARANTINE_LOCAL)
        }
        return mapping.get(zone, str(BASE_DIR))
    
    # Cloud (S3) Paths
    mapping_s3 = {
        "raw": f"s3://{S3_BUCKET}/raw/",
        "curated": f"s3://{S3_BUCKET}/curated/",
        "results": f"s3://{S3_BUCKET}/results/",
        "audit": f"s3://{S3_BUCKET}/audit/",
        "quarantine": f"s3://{S3_BUCKET}/quarantine/"
    }
    return mapping_s3.get(zone, f"s3://{S3_BUCKET}/")

# Ensure local directories exist
if not os.environ.get("GITHUB_ACTIONS"):
    for d in [DIR_RAW, DIR_CURATED_LOCAL, DIR_RESULTS_LOCAL, DIR_AUDIT_LOCAL, DIR_QUARANTINE_LOCAL, DIR_LOGS]:
        d.parent.mkdir(parents=True, exist_ok=True)
        d.mkdir(parents=True, exist_ok=True)
