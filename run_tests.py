"""Run Phase H unit tests and output results."""
import subprocess
import sys

result = subprocess.run(
    [sys.executable, "-m", "pytest",
     "tests/unit/test_evidence_card.py",
     "tests/unit/test_query_templates.py",
     "tests/unit/test_cleaner.py",
     "tests/unit/test_dedup.py",
     "tests/unit/test_sampler.py",
     "tests/unit/test_confidence.py",
     "tests/unit/test_risk_flags.py",
     "tests/unit/test_audit_log.py",
     "tests/unit/test_expiration.py",
     "-v", "--tb=short"],
    capture_output=True, text=True, cwd=r"e:\agent\test\hotel-advisor"
)
with open(r"e:\agent\test\hotel-advisor\test_results.txt", "w", encoding="utf-8") as f:
    f.write(result.stdout)
    f.write(result.stderr)
    f.write(f"\nExit code: {result.returncode}\n")
print(f"Done. Exit code: {result.returncode}")
