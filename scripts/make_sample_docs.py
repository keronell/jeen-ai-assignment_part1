"""Generate the sample documents used in the README demo.

Usage:
    python scripts/make_sample_docs.py [--out-dir docs]

Requires reportlab (listed in requirements-dev.txt). The generated PDF uses
real text wrapping, so each paragraph spans several lines in the PDF. That
exercises the paragraph-rebuilding logic in retrieval/clean.py.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

SUPPORT_GUIDE = [
    ("h", "Acme Cloud Customer Support Guide"),
    ("h", "Password Recovery"),
    (
        "p",
        "If you cannot sign in because you no longer remember your password, open the "
        "sign-in page and select the Forgot password link below the login form. Enter the "
        "email address registered to your account and we will send a reset link that stays "
        "valid for thirty minutes. Follow the link, choose a new password of at least twelve "
        "characters, and sign in again. If the reset email does not arrive within five "
        "minutes, check your spam folder before contacting support.",
    ),
    ("h", "Invoices and Billing History"),
    (
        "p",
        "Every invoice we issue is stored in the Billing section of your account dashboard. "
        "Open Settings, choose Billing, and select Invoice history to see a list of all "
        "past statements ordered by month. Each statement can be downloaded as a PDF for "
        "your accounting team. Invoices are generated on the first business day of each "
        "month and are also emailed to the billing contact on file.",
    ),
    ("h", "Cancelling Your Subscription"),
    (
        "p",
        "You can end your plan at any time without calling us. Go to Settings, select "
        "Subscription, and click Cancel plan. Your workspace remains fully available until "
        "the end of the current billing period, after which it switches to read-only mode. "
        "We keep your data for ninety days after cancellation, so you can export it or "
        "reactivate the plan without losing anything.",
    ),
]


def build_support_guide(path: Path) -> None:
    styles = getSampleStyleSheet()
    story = []
    for kind, text in SUPPORT_GUIDE:
        story.append(Paragraph(text, styles["Heading2" if kind == "h" else "BodyText"]))
        story.append(Spacer(1, 8))
    SimpleDocTemplate(str(path), pagesize=A4, title="Acme Cloud Customer Support Guide").build(story)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out-dir", type=Path, default=Path(__file__).resolve().parent.parent / "docs")
    args = parser.parse_args()
    args.out_dir.mkdir(parents=True, exist_ok=True)
    target = args.out_dir / "support-guide.pdf"
    build_support_guide(target)
    print(f"Wrote {target.name}")


if __name__ == "__main__":
    main()
