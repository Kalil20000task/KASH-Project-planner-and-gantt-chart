"""Run every test suite:  python run_tests.py   (offline: mock AI, temporary databases, fake Microsoft APIs)"""
import subprocess
import sys

SUITES = ["tests.test_flow", "tests.test_analytics", "tests.test_teams", "tests.test_outlook_graph"]
failed = [s for s in SUITES if subprocess.call([sys.executable, "-m", s]) != 0]
print("\nALL SUITES PASSED" if not failed else f"\nFAILED: {', '.join(failed)}")
sys.exit(1 if failed else 0)
