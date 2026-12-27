"""Command line: python -m clinguard <command>"""
import argparse
import sys

from . import pipeline, query, question, report
from .ingest import DataError

# Commands still to come, and the phase that builds each one.
PLANNED = {"question": 4, "serve": 4, "badinputs": 5, "attack": 6}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="clinguard", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    run = commands.add_parser("run", help="run the whole pipeline on a data folder")
    run.add_argument("--data", required=True, help="folder holding the four CSV files")
    run.add_argument("--out", default="out", help="output folder (default: out)")

    verify = commands.add_parser("verify", help="check the answer with pandas")
    verify.add_argument("--data", required=True, help="folder holding the four CSV files")
    verify.add_argument("--out", default="out", help="folder holding the private store (default: out)")
    verify.add_argument("--file", default=question.DEFAULT_FILE, help="question JSON file")

    ask = commands.add_parser("question", help="answer a question file")
    ask.add_argument("--file", required=True, help="question JSON file")

    commands.add_parser("serve", help="start the query API")
    commands.add_parser("badinputs", help="run the bad input tests")
    commands.add_parser("attack", help="run the privacy attack simulator")
    return parser


def run(args) -> int:
    print(report.as_text(pipeline.run(pipeline.connect(), args.data, args.out)))
    print(f"Report and logs written to {args.out}")
    return 0


def verify(args) -> int:
    print(question.load(args.file).question)
    found = pipeline.check(args.data, args.out, args.file)
    for way, patients in found.items():
        print(f"  {way + ':':<30} {query.show_count(patients)}")
    first, *others = found.values()
    same = all(patients == first for patients in others)
    print(f"  {'Same set of patients:':<30} {'yes' if same else 'NO'}")
    if not same:
        print("  If the data or the secret key has changed, run the pipeline again first.")
    return 0 if same else 1


def main() -> int:
    args = build_parser().parse_args()
    built = {"run": run, "verify": verify}
    if args.command in built:
        try:
            return built[args.command](args)
        except DataError as error:
            print(f"Error: {error}", file=sys.stderr)
            return 1
    print(f"'{args.command}' is not built yet (phase {PLANNED[args.command]}).", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
