"""Command line: python -m clinguard <command>"""
import argparse
import sys

import duckdb

from . import attack, badinputs, guard, metamorphic, pipeline, question, report
from .ingest import DataError


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="clinguard", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    def command(name: str, what: str, data: bool = False, out: str = "") -> argparse.ArgumentParser:
        """Add a command, with --data if it reads the CSV files and --out if it uses an output folder."""
        added = commands.add_parser(name, help=what)
        if data:
            added.add_argument("--data", required=True, help="folder holding the four CSV files")
        if out:
            added.add_argument("--out", default=out, help=f"output folder, with the private store (default: {out})")
        return added

    command("run", "run the whole pipeline on a data folder", data=True, out="out")
    command("verify", "check the answer with pandas", data=True, out="out").add_argument(
        "--file", default=question.DEFAULT_FILE, help="question JSON file")
    command("question", "answer a question file", out="out").add_argument(
        "--file", required=True, help="question JSON file")
    command("serve", "start the query API on this computer", out="out").add_argument(
        "--port", type=int, default=8000)
    command("history", "how many counts the guard remembers", out="out").add_argument(
        "--clear", action="store_true", help="forget them; the default question is released again")
    command("demo", "build a separate store with a new key and another default question",
            data=True, out="out-demo").add_argument(
        "--file", required=True, help="question JSON file to release first")
    command("badinputs", "run the bad input tests on a small sample", data=True)
    command("metamorphic", "change a small sample in ways that should not matter, and compare", data=True)
    command("attack", "attack the API on a small sample, with the guard off and on", data=True, out="out")
    return parser


def run(args) -> int:
    print(report.as_text(pipeline.run(pipeline.connect(), args.data, args.out)))
    print(f"Report and logs written to {args.out}")
    return 0


def demo(args) -> int:
    print(report.as_text(pipeline.run_demo(pipeline.connect(), args.data, args.out, args.file)))
    print(f"Demo store written to {args.out}. Use --out {args.out} with question, serve, verify and history.")
    print("It has its own history, so do not give the same person answers from it and from the main store.")
    return 0


def verify(args) -> int:
    print(question.load(args.file).question)
    found = pipeline.check(args.data, args.out, args.file)
    first, *others = found.values()
    if any(patients != first for patients in others):
        print("  Same set of patients: NO, so no count is shown.")
        print("  If the data or the secret key has changed, run the pipeline again first.")
        return 1
    answer = guard.as_text(guard.GuardedStore(args.out).release_set(first))
    for way in found:
        print(f"  {way + ':':<30} {answer}")
    print(f"  {'Same set of patients:':<30} yes")
    return 0


def ask_question(args) -> int:
    ask = question.load(args.file)
    funnel = guard.GuardedStore(args.out).funnel(ask)
    print(ask.question)
    print(f"\nAnswer: {guard.as_text(funnel[-1]['count'])}\n")
    print("How it was counted:", *question.explain(ask), sep="\n  - ")
    print("\nStep by step:", *guard.funnel_lines(funnel), sep="\n")
    return 0


def serve(args) -> int:
    import uvicorn

    from .api import create_app
    guard.GuardedStore(args.out).history_size()  # stop now if there is no store
    uvicorn.run(create_app(args.out), host="127.0.0.1", port=args.port)
    return 0


def history(args) -> int:
    guarded = guard.GuardedStore(args.out)
    if args.clear:
        guarded.clear_history()
        print("History cleared. The default question was released again first.")
    print(f"Released patient sets remembered for this store: {guarded.history_size()}")
    return 0


def main() -> int:
    args = build_parser().parse_args()
    commands = {"run": run, "verify": verify, "question": ask_question, "serve": serve, "history": history,
                "demo": demo, "badinputs": lambda a: badinputs.main(a.data),
                "metamorphic": lambda a: metamorphic.main(a.data),
                "attack": lambda a: attack.main(a.data, a.out)}
    try:
        return commands[args.command](args)
    except DataError as error:
        problem = str(error)
    except OSError as error:
        problem = f"cannot use a file or folder ({error.strerror}). Is it open in another program?"
    except duckdb.Error as error:
        # DuckDB messages can quote the data, so only the kind of error is shown.
        problem = f"the database stopped ({type(error).__name__})"
    print(f"Error: {problem}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
