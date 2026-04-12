"""
MediFlow Cloud — Synthetic Healthcare Data Generator
=====================================================
Generates clinically realistic patient data using joint probability
distributions, real ICD-10 prevalence weights, and Synthea-style
co-morbidity correlations.

HIPAA note: All data is synthetic. No real PHI is used or generated.

Usage:
    python generate_synthetic_data.py --records 1000 --output data/raw/
"""

import argparse
import hashlib
import json
import logging
import os
import random
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger(__name__)

# ─── Clinically realistic distributions ───────────────────────────────────────

# Age distribution: skewed older (US hospital population)
AGE_DIST = {"weights": [5, 8, 10, 15, 22, 25, 15], "bins": [18, 30, 40, 50, 60, 70, 80, 95]}

# ICD-10 with real prevalence weights (CDC 2023 data)
DIAGNOSES = {
    "I10":   {"name": "Essential hypertension",       "weight": 0.22, "age_min": 35},
    "E11.9": {"name": "Type 2 diabetes",               "weight": 0.14, "age_min": 30},
    "J44.9": {"name": "COPD",                          "weight": 0.08, "age_min": 45},
    "I50.9": {"name": "Heart failure",                 "weight": 0.07, "age_min": 50},
    "N18.3": {"name": "CKD stage 3",                   "weight": 0.06, "age_min": 40},
    "E78.5": {"name": "Hyperlipidemia",                "weight": 0.10, "age_min": 30},
    "J45.9": {"name": "Asthma",                        "weight": 0.09, "age_min": 18},
    "M79.3": {"name": "Panniculitis",                  "weight": 0.04, "age_min": 18},
    "F32.9": {"name": "Major depression",              "weight": 0.07, "age_min": 18},
    "I25.10":{"name": "Coronary artery disease",       "weight": 0.05, "age_min": 45},
    "Z87.891":{"name": "Personal history of nicotine", "weight": 0.08, "age_min": 25},
}

# Co-morbidity map: given primary dx, co-occurring dx probabilities
COMORBIDITIES = {
    "I10":   {"E11.9": 0.30, "N18.3": 0.20, "E78.5": 0.25, "I50.9": 0.15},
    "E11.9": {"I10":   0.60, "N18.3": 0.30, "I25.10": 0.20, "E78.5": 0.35},
    "I50.9": {"I10":   0.70, "N18.3": 0.40, "I25.10": 0.50, "E11.9": 0.30},
    "J44.9": {"J45.9": 0.20, "F32.9": 0.25, "Z87.891": 0.60},
}

DEPARTMENTS = [
    "Cardiology", "Neurology", "Orthopedics", "Pulmonology",
    "Nephrology", "Oncology", "General Medicine", "Emergency",
]

# CPT procedure codes with realistic per-department mapping
PROCEDURES = {
    "Cardiology":       ["99213", "93000", "93306", "99214", "71046"],
    "Neurology":        ["99214", "95816", "70553", "99213"],
    "Orthopedics":      ["99213", "73721", "27447", "99214"],
    "Pulmonology":      ["99214", "94060", "71046", "71250"],
    "Nephrology":       ["99214", "90935", "99213"],
    "Oncology":         ["99215", "96413", "77067", "99214"],
    "General Medicine": ["99213", "99214", "99284", "99285"],
    "Emergency":        ["99284", "99285", "99283"],
}

# Readmission risk weights per primary diagnosis (literature-based)
READMIT_RISK = {
    "I50.9":  0.28,  # Heart failure — highest readmit
    "N18.3":  0.24,
    "I25.10": 0.22,
    "E11.9":  0.19,
    "I10":    0.16,
    "J44.9":  0.21,
    "J45.9":  0.12,
    "F32.9":  0.14,
    "E78.5":  0.10,
    "M79.3":  0.08,
    "Z87.891":0.09,
}

# SES index — correlated with ZIP region prefix (realistic disparity pattern)
ZIP_SES_MAP = {
    "1": 0.72, "2": 0.65, "3": 0.58, "4": 0.63, "5": 0.70,
    "6": 0.55, "7": 0.48, "8": 0.60, "9": 0.75, "0": 0.52,
}


def sample_age() -> int:
    bins = AGE_DIST["bins"]
    weights = AGE_DIST["weights"]
    bin_idx = random.choices(range(len(weights)), weights=weights)[0]
    return random.randint(bins[bin_idx], bins[bin_idx + 1])


def sample_diagnosis(age: int) -> str:
    eligible = {k: v for k, v in DIAGNOSES.items() if age >= v["age_min"]}
    codes = list(eligible.keys())
    weights = [eligible[c]["weight"] for c in codes]
    return random.choices(codes, weights=weights)[0]


def sample_comorbidities(primary_dx: str) -> list:
    comorbs = COMORBIDITIES.get(primary_dx, {})
    return [dx for dx, prob in comorbs.items() if random.random() < prob]


def compute_readmit(primary_dx: str, age: int, los: int, ses: float) -> int:
    base = READMIT_RISK.get(primary_dx, 0.12)
    age_factor = 1.0 + max(0, (age - 65) * 0.005)   # older → higher risk
    los_factor  = 1.0 + max(0, (los - 7) * 0.02)     # longer stay → higher risk
    ses_factor  = 1.0 + (1.0 - ses) * 0.3             # lower SES → higher risk
    risk = min(base * age_factor * los_factor * ses_factor, 0.90)
    return int(random.random() < risk)


def generate_zip() -> str:
    return f"{random.randint(10000, 99999):05d}"


def generate_records(n: int, seed: int = 42) -> pd.DataFrame:
    random.seed(seed)
    np.random.seed(seed)

    records = []
    start_date = datetime(2024, 1, 1)

    for i in range(1, n + 1):
        age = sample_age()
        primary_dx = sample_diagnosis(age)
        comorbidities = sample_comorbidities(primary_dx)
        department = random.choice(DEPARTMENTS)
        procedure = random.choice(PROCEDURES.get(department, ["99213"]))
        los = max(1, int(np.random.lognormal(mean=1.8, sigma=0.8)))  # log-normal LOS
        los = min(los, 90)
        zip_code = generate_zip()
        ses = ZIP_SES_MAP.get(zip_code[0], 0.60) + random.gauss(0, 0.08)
        ses = round(max(0.1, min(1.0, ses)), 3)
        admission_date = start_date + timedelta(days=random.randint(0, 364))
        discharge_date = admission_date + timedelta(days=los)
        readmitted = compute_readmit(primary_dx, age, los, ses)

        records.append({
            "patient_id": i,
            "age": age,
            "gender": random.choice(["M", "F"]),
            "department": department,
            "primary_icd10": primary_dx,
            "primary_icd10_name": DIAGNOSES[primary_dx]["name"],
            "comorbidities": "|".join(comorbidities),
            "procedure_code": procedure,
            "admission_date": admission_date.strftime("%Y-%m-%d"),
            "discharge_date": discharge_date.strftime("%Y-%m-%d"),
            "length_of_stay": los,
            "readmitted_30days": readmitted,
            "zip_code_3digit": zip_code[:3],      # HIPAA Safe Harbor: 3-digit ZIP only
            "socioeconomic_status_index": ses,
            "data_source": "synthetic_v2",
            "generated_at": datetime.utcnow().isoformat(),
        })

    df = pd.DataFrame(records)
    log.info(f"Generated {len(df)} records | readmit rate: {df['readmitted_30days'].mean()*100:.1f}%")
    log.info(f"Age distribution: mean={df['age'].mean():.1f} | median={df['age'].median():.0f}")
    log.info(f"Top diagnosis: {df['primary_icd10'].value_counts().idxmax()}")
    return df


def validate_output(df: pd.DataFrame) -> bool:
    """Basic data quality assertions before writing."""
    checks = {
        "no null patient_id": df["patient_id"].isna().sum() == 0,
        "age in range 18-95": df["age"].between(18, 95).all(),
        "los > 0": (df["length_of_stay"] > 0).all(),
        "readmit binary": df["readmitted_30days"].isin([0, 1]).all(),
        "no full ZIP retained": df.get("zip_code") is None,  # must not exist
        "ses in 0-1": df["socioeconomic_status_index"].between(0, 1).all(),
    }
    failed = [k for k, v in checks.items() if not v]
    if failed:
        log.error(f"VALIDATION FAILED: {failed}")
        return False
    log.info(f"All {len(checks)} data quality checks passed.")
    return True


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--records", type=int, default=1000)
    parser.add_argument("--output", default="data/raw")
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    Path(args.output).mkdir(parents=True, exist_ok=True)
    df = generate_records(args.records, seed=args.seed)

    if not validate_output(df):
        raise SystemExit("Data validation failed. Aborting write.")

    out_path = Path(args.output) / "synthetic_patient_data.csv"
    df.to_csv(out_path, index=False)
    log.info(f"Saved to {out_path} ({out_path.stat().st_size / 1024:.1f} KB)")
