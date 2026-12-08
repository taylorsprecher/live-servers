#!/usr/bin/env python3
"""charges.py - The log for charges.

Appends charge rows to charges.csv with columns:
    timestamp, source, description, amount, currency, note

Usage:
    python3 charges.py add <source> <amount> <description...>
                           [--currency USD] [--note "..."]
    python3 charges.py list

Python 3, standard library only. No charges are ever invented here -
rows are added only from figures verified elsewhere.
"""

import argparse
import csv
import os
import sys
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
CSV_PATH = os.path.join(HERE, "charges.csv")
FIELDS = ["timestamp", "source", "description", "amount", "currency", "note"]


def ensure_file():
    if not os.path.exists(CSV_PATH):
        with open(CSV_PATH, "w", newline="") as fh:
            csv.DictWriter(fh, fieldnames=FIELDS).writeheader()


def cmd_add(args):
    ensure_file()
    row = {
        "timestamp": datetime.now().astimezone().isoformat(timespec="seconds"),
        "source": args.source,
        "description": " ".join(args.description),
        "amount": args.amount,
        "currency": args.currency,
        "note": args.note or "",
    }
    with open(CSV_PATH, "a", newline="") as fh:
        csv.DictWriter(fh, fieldnames=FIELDS).writerow(row)
    print("added: {timestamp} | {source} | {description} | {amount} "
          "{currency}".format(**row))
    return 0


def cmd_list(_args):
    ensure_file()
    with open(CSV_PATH, newline="") as fh:
        rows = list(csv.DictReader(fh))
    if not rows:
        print("(no charges logged)")
        return 0
    for r in rows:
        print("{timestamp} | {source} | {description} | {amount} {currency}"
              " | {note}".format(**r))
    print("({} charge row(s))".format(len(rows)))
    return 0


def main():
    parser = argparse.ArgumentParser(description="The log for charges.")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_add = sub.add_parser("add", help="append a charge row")
    p_add.add_argument("source")
    p_add.add_argument("amount")
    p_add.add_argument("description", nargs="+")
    p_add.add_argument("--currency", default="USD")
    p_add.add_argument("--note", default="")
    p_add.set_defaults(func=cmd_add)
    p_list = sub.add_parser("list", help="print the charges log")
    p_list.set_defaults(func=cmd_list)
    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
