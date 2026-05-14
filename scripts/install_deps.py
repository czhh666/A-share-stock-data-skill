#!/usr/bin/env python3
"""Install dependencies for China Stock Data Fetcher."""

import subprocess
import sys

REQUIREMENTS = [
    "pandas>=2.0.0",
    "numpy>=1.24.0",
    "efinance>=0.5.5",
    "akshare>=1.12.0",
    "yfinance>=0.2.0",
    "tushare>=1.4.0",
    "baostock>=0.8.0",
    "requests>=2.31.0",
    "mootdx>=1.0.0",
]

OPTIONAL = [
    "pytdx>=1.72",  # 通达信 data, optional
]

def main():
    print("Installing China Stock Data Fetcher dependencies...")
    print(f"Python: {sys.version}\n")

    # Install required
    for pkg in REQUIREMENTS:
        print(f"Installing {pkg}...")
        subprocess.check_call([sys.executable, "-m", "pip", "install", pkg])

    # Install optional (ignore failures)
    for pkg in OPTIONAL:
        try:
            print(f"Installing optional {pkg}...")
            subprocess.check_call([sys.executable, "-m", "pip", "install", pkg])
        except subprocess.CalledProcessError:
            print(f"  (optional) {pkg} install skipped")

    print("\nDone! All dependencies installed.")
    print("To use Tushare Pro, set environment variable: TUSHARE_TOKEN=your_token")

if __name__ == "__main__":
    main()
