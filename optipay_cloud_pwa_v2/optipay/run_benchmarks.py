"""CLI script to run OptiPay Benchmarks and export presentation chart + JSON report."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from solver.benchmarks import run_benchmarks

if __name__ == "__main__":
    out_chart = ROOT / "docs" / "benchmark_results.png"
    out_json = ROOT / "docs" / "benchmark_results.json"
    print("Running OptiPay MILP vs Greedy vs FIFO vs Default Card benchmarks (50 scenarios x 20 purchases)...")
    report = run_benchmarks(num_scenarios=50, purchases_per_scenario=20, save_chart_path=str(out_chart))
    with open(out_json, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    print(json.dumps(report["results"], ensure_ascii=False, indent=2))
    print(f"Saved chart to: {out_chart}")
    print(f"Saved JSON to:  {out_json}")
