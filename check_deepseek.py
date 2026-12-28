"""Smoke test with fixed fictional examples only. Never put secrets on the command line."""
import argparse
import getpass
import json
import os
import sys

from statdesk import DeskError
from statdesk.agent import CASES, test_cloud


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("case", choices=[*CASES, "all"], nargs="?", default="ancova")
    case = parser.parse_args().case
    key = os.environ.get("DEEPSEEK_API_KEY")
    if not key:
        if not sys.stdin.isatty():
            sys.exit("Please use an interactive terminal or the DEEPSEEK_API_KEY environment variable.")
        key = getpass.getpass("DeepSeek API key (hidden): ").strip()
    for task in CASES if case == "all" else [case]:
        result = test_cloud(key, task)
        print(json.dumps(result, ensure_ascii=False))
        if not result["matched"]:
            sys.exit("Unexpected tool suggestion.")


if __name__ == "__main__":
    try:
        main()
    except DeskError as e:
        sys.exit(str(e))
