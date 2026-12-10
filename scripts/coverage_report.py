"""Run repository tests and report statement and branch coverage."""

from io import StringIO
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from coverage import Coverage

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    with TemporaryDirectory(prefix="skyte-tools-coverage-") as directory:
        coverage = Coverage(
            config_file=str(REPOSITORY_ROOT / "pyproject.toml"),
            data_file=str(Path(directory) / ".coverage"),
        )
        with coverage.collect():
            suite = unittest.defaultTestLoader.discover(str(REPOSITORY_ROOT / "tests"))
            result = unittest.TextTestRunner(verbosity=2).run(suite)
        if not result.testsRun:
            raise SystemExit("No tests were discovered.")

        coverage.combine()
        coverage.report(show_missing=True, skip_empty=True)
        if summary_path := os.environ.get("GITHUB_STEP_SUMMARY"):
            markdown = StringIO()
            coverage.report(file=markdown, output_format="markdown", show_missing=True, skip_empty=True)
            header, separator, *rows = markdown.getvalue().splitlines(keepends=True)
            for index, row in enumerate(rows):
                if row.startswith("| **TOTAL**"):
                    rows.insert(0, rows.pop(index))
                    break
            with Path(summary_path).open("a", encoding="utf-8") as summary:
                summary.write("## Test coverage\n\n")
                summary.writelines((header, separator, *rows))
        else:
            report_dir = REPOSITORY_ROOT / "htmlcov"
            coverage.html_report(directory=str(report_dir), title="Skyte Tools Coverage", skip_empty=True)
            print(f"HTML report: {report_dir / 'index.html'}")

    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())
