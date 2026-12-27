"""Command line: python -m clinguard <command>"""
import argparse
import sys

from . import attack, badinputs, guard, metamorphic, pipeline, question, report
from .ingest import DataError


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
    ask.add_argument("--out", default="out", help="folder holding the private store (default: out)")

    serve = commands.add_parser("serve", help="start the query API on this computer")
    serve.add_argument("--out", default="out", help="folder holding the private store (default: out)")
    serve.add_argument("--port", type=int, default=8000)

    history = commands.add_parser("history", help="how many counts the guard remembers")
    history.add_argument("--out", default="out", help="folder holding the private store (default: out)")
    history.add_argument("--clear", action="store_true", help="forget them; the default question is released again")

    demo = commands.add_parser("demo", help="build a separate store with a new key and another default question")
    demo.add_argument("--data", required=True, help="folder holding the four CSV files")
    demo.add_argument("--file", required=True, help="question JSON file to release first")
    demo.add_argument("--out", default="out-demo", help="output folder (default: out-demo)")

    for name, what in [("badinputs", "run the bad input tests"),
                       ("metamorphic", "change the input in ways that should not matter, and compare")]:
        commands.add_parser(name, help=what).add_argument(
            "--data", required=True, help="folder holding the four CSV files; a small sample is used")

    attacks = commands.add_parser("attack", help="attack the API on a sample, with the guard off and on")
    attacks.add_argument("--data", required=True, help="folder holding the four CSV files; a small sample is used")
    attacks.add_argument("--out", default="out", help="folder for attack_report.md (default: out)")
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
        print(f"Error: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
