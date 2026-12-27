"""Command line: python -m clinguard <command>"""
import argparse
import sys

from . import pipeline, report
from .ingest import DataError

# Commands still to come, and the phase that builds each one.
PLANNED = {"verify": 2, "question": 4, "serve": 4, "badinputs": 5, "attack": 6}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="clinguard", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    run = commands.add_parser("run", help="run the whole pipeline on a data folder")
    run.add_argument("--data", required=True, help="folder holding the four CSV files")
    run.add_argument("--out", default="out", help="output folder (default: out)")

    verify = commands.add_parser("verify", help="check the answer with pandas")
    verify.add_argument("--data", required=True, help="folder holding the four CSV files")

    question = commands.add_parser("question", help="answer a question file")
    question.add_argument("--file", required=True, help="question JSON file")

    commands.add_parser("serve", help="start the query API")
    commands.add_parser("badinputs", help="run the bad input tests")
    commands.add_parser("attack", help="run the privacy attack simulator")
    return parser


def run(args) -> int:
    try:
        result = pipeline.run(pipeline.connect(), args.data, args.out)
    except DataError as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    print(report.as_text(result))
    print(f"Report and logs written to {args.out}")
    return 0


def main() -> int:
    args = build_parser().parse_args()
    if args.command == "run":
        return run(args)
    print(f"'{args.command}' is not built yet (phase {PLANNED[args.command]}).", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
