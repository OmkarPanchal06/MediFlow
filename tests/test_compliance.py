"""
MediFlow Cloud — HIPAA Compliance & Logic Tests
================================================
Verifies that:
1. PII (Patient IDs, Full ZIPs) never leaks to the curated zone.
2. HMAC de-identification is consistent and secure.
3. Data quality logic correctly identifies invalid records.
"""

import os
import sys
import pytest
import pandas as pd
from pathlib import Path

import importlib.util

# Correctly import from core.config
sys.path.append(str(Path(__file__).parent.parent))
import core.config as config

# Load 2_etl_pipeline/etl_pipeline.py dynamically since it starts with a number
etl_path = Path(__file__).parent.parent / "2_etl_pipeline" / "etl_pipeline.py"
spec = importlib.util.spec_from_file_location("etl_pipeline", str(etl_path))
etl_mod = importlib.util.module_from_spec(spec)
sys.modules["etl_pipeline"] = etl_mod  # Inject into sys.modules so imports within etl_mod work
spec.loader.exec_module(etl_mod)

_hmac_sha256 = etl_mod._hmac_sha256
run_quality_checks = etl_mod.run_quality_checks

def test_hmac_consistency():
    """Ensure HMAC produces identical hashes for identical IDs/secrets."""
    secret = "test-secret"
    val = "P12345"
    h1 = _hmac_sha256(val, secret)
    h2 = _hmac_sha256(val, secret)
    assert h1 == h2
    assert h1 != val
    assert len(h1) == 64  # SHA256 hex length

def test_hmac_secret_impact():
    """Different secrets must produce different hashes for the same ID."""
    val = "P12345"
    h1 = _hmac_sha256(val, "secret-a")
    h2 = _hmac_sha256(val, "secret-b")
    assert h1 != h2

def test_quality_gate_logic():
    """Test that the 14-rule quality gate catches invalid data."""
    data = {
        "patient_id": ["P1", "P2", "P3", "P4"],
        "age": [30, 150, 45, 10],            # 150 and 10 are invalid (rules: 18-95)
        "gender": ["M", "F", "X", "M"],      # X is invalid
        "department": ["Cardiology", "Emergency", "Magic", "Cardiology"], # Magic is invalid
        "length_of_stay": [5, -1, 10, 5],     # -1 is invalid
        "readmitted_30days": [0, 1, 0, 0],
        "zip_code_3digit": ["902", "123", "abc", "90210"], # abc (not len 3) and 90210 are invalid
        "socioeconomic_status_index": [0.5, 0.5, 0.5, 1.5], # 1.5 is invalid
        "admission_date": ["2024-01-01", "2024-01-01", "2024-01-01", "2024-01-01"],
        "primary_icd10": ["I10", "I10", "I10", "I10"],
    }
    df = pd.DataFrame(data)
    
    # Mock the VALID sets if needed, but we use the real ones from ETL
    clean_df, quarantine_df = run_quality_checks(df)
    
    assert len(clean_df) == 1  # Only P1 is fully valid
    assert "P1" in clean_df["patient_id"].values
    assert len(quarantine_df) == 3

def test_pii_leakage_safety():
    """CRITICAL: Ensure that curated Parquet files do not contain forbidden columns."""
    curated_dir = Path(config.get_path("curated"))
    if not curated_dir.exists():
        pytest.skip("Curated directory missing. Run pipeline first.")
        
    parquet_files = list(curated_dir.rglob("*.parquet"))
    if not parquet_files:
        pytest.skip("No Parquet files found to scan.")
        
    forbidden_cols = ["patient_id", "zip_code", "name", "ssn", "phone", "email"]
    
    for pf in parquet_files:
        df = pd.read_parquet(pf)
        found = [col for col in forbidden_cols if col in df.columns]
        assert not found, f"SECURITY VULNERABILITY: Forbidden columns {found} found in {pf}"
        
        # Verify ZIP truncation
        if "zip_code_3digit" in df.columns:
            invalid_zips = df[df["zip_code_3digit"].astype(str).str.len() != 3]
            assert len(invalid_zips) == 0, f"SECURITY VULNERABILITY: Non-truncated ZIPs found in {pf}"

if __name__ == "__main__":
    # Small test runner if run directly
    pytest.main([__file__])
