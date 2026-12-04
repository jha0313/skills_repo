"""Print or install the PR Review Lite workflow into a local Git checkout."""
import argparse
from pathlib import Path
import subprocess
import sys

KIT = Path(__file__).resolve().parent / "kit"
FILES = {
    ".github/pr-review-lite/review.py": "review.py",
    ".github/workflows/pr-review-lite.yml": "pr-review-lite.yml",
}
# --auto-merge on: the job may merge, so it needs write access and time to wait for CI.
AUTO_MERGE = (
    ("  contents: read\n", "  contents: write\n"),
    ("    timeout-minutes: 5\n", "    timeout-minutes: 30\n"),
    (' --post\n', ' --post --merge-if-ready --wait-ci 20\n'),
)


def workflow(auto_merge):
    text = (KIT / "pr-review-lite.yml").read_text(encoding="utf-8")
    if auto_merge:
        for old, new in AUTO_MERGE:
            if text.count(old) != 1:
                raise ValueError(f"Unexpected workflow template near {old.strip()!r}")
            text = text.replace(old, new)
    return text.encode()


def pr_ci(root):
    """Workflows other than this one that run on pull requests; auto-merge waits for one of them to pass."""
    folder = root / ".github" / "workflows"
    found = sorted(path.name for path in folder.glob("*.y*ml") if path.is_file()
                   and path.name != "pr-review-lite.yml" and "pull_request" in path.read_text(errors="ignore"))
    return found


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", type=Path, help="root of the Git checkout to install into")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="preview (default)")
    mode.add_argument("--apply", action="store_true", help="write only the listed files")
    parser.add_argument("--auto-merge", choices=("on", "off"),
                        help="on: merge when CI passes and the overall signal is not red (recommended)")
    args = parser.parse_args()
    if args.apply and not args.auto_merge:
        parser.error("Choose --auto-merge on (merge when CI passes and the overall signal is not red; "
                     "recommended) or --auto-merge off.")
    root = args.target.resolve()
    if not root.is_dir():
        parser.error("Target directory does not exist. Pass a local checkout path or run git init <target> first.")
    try:
        checked = subprocess.run(
            ["git", "-C", str(root), "rev-parse", "--show-toplevel"],
            check=False, capture_output=True, text=True,
        )
    except FileNotFoundError:
        parser.error("Git was not found. Install Git and add it to PATH.")
    if checked.returncode or Path(checked.stdout.strip()).resolve() != root:
        parser.error("Pass the repository root. For a new directory, run git init <target> first.")
    pending = {}
    for relative, source in FILES.items():
        dest = root / relative
        content = (workflow(args.auto_merge == "on") if source.endswith(".yml")
                   else (KIT / source).read_bytes())
        if dest.resolve() != dest or dest.is_symlink():
            parser.error(f"Refusing symlink in destination: {relative}")
        if any(parent.exists() and not parent.is_dir() for parent in (dest.parent, dest.parent.parent)):
            parser.error(f"Expected a directory for {relative}")
        if dest.exists() and (not dest.is_file() or dest.read_bytes() != content):
            parser.error(f"Destination already differs: {relative}. Compare it with kit/{source} before retrying.")
        if not dest.exists():
            pending[dest] = content
        print(f"{'WRITE' if dest in pending else 'KEEP'} {relative}")
    if args.apply:
        created = []
        try:
            for dest, content in pending.items():
                dest.parent.mkdir(parents=True, exist_ok=True)
                with dest.open("xb") as file:
                    created.append(dest)
                    file.write(content)
        except OSError:
            for dest in created:
                dest.unlink(missing_ok=True)
            sys.exit("Setup could not write the files.")
    print("Mode:", "apply" if args.apply else "dry-run")
    ci = pr_ci(root)
    print("PR CI:", ", ".join(ci) if ci else "none found in .github/workflows. Auto-merge only merges after a "
          "successful check, so with no CI it holds every PR")
    print("Auto-merge:", {"on": "on (CI passed and overall signal not red)", "off": "off"}.get(
        args.auto_merge, "not chosen; pass --auto-merge on (recommended) or off" if ci
        else "not chosen; pass --auto-merge off (recommended until PR CI exists) or on"))
    print("Optional Codex review: gh secret set PR_REVIEW_OPENAI_API_KEY -R OWNER/REPO")
    print("  or Settings > Secrets and variables > Actions > New repository secret")
    print("Optional Actions variables: PR_REVIEW_MODEL, PR_REVIEW_LANGUAGE")


if __name__ == "__main__":
    main()
