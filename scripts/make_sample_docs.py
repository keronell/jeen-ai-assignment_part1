"""Generate the sample documents used in the README demo.

Usage:
    python scripts/make_sample_docs.py [--out-dir docs] [--force]

Writes docs/support-guide.pdf and docs/billing-faq.docx.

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


BILLING_FAQ = [
    ("title", "Acme Cloud Billing FAQ"),
    ("h", "Which payment methods do you accept?"),
    (
        "p",
        "We accept major credit cards, e.g. Visa, Mastercard and American Express, as well as "
        "bank transfers for annual plans. Payments are processed in U.S. dollars by default. "
        "Customers in the EU can switch the billing currency to euros in Settings.",
    ),
    ("h", "How do refunds work?"),
    (
        "p",
        "If you cancel within fourteen days of a new annual subscription, you receive a full "
        "refund. After that period, unused months are not refunded, but your plan stays active "
        "until the end of the term. Refunds are returned to the original payment method within "
        "five to ten business days.",
    ),
    ("h", "What happens when a payment fails?"),
    (
        "p",
        "When a card payment fails we retry it automatically three times over the following "
        "week, and each retry is announced by email to the billing contact so that someone on "
        "your team has the chance to update the card details, confirm that the bank has not "
        "blocked the charge, or switch to a bank transfer before the final attempt, because "
        "after the third failed attempt the workspace is moved to read-only mode until the "
        "outstanding balance is paid in full and the account is reactivated by our billing "
        "team, which usually happens within one business day of the payment arriving.",
    ),
    ("h", "Can I get invoices with my company's VAT number?"),
    (
        "p",
        "Yes. Add your company name, address and VAT number under Settings, then Billing "
        "details. New invoices will include them automatically. Contact Dr. Rivera's finance "
        "team if you need an earlier invoice reissued",
    ),
]


def build_billing_faq(path: Path) -> None:
    """Write the sample billing FAQ (DOCX) to ``path``."""
    import docx

    document = docx.Document()
    for kind, text in BILLING_FAQ:
        if kind == "title":
            document.add_heading(text, level=0)
        elif kind == "h":
            document.add_heading(text, level=2)
        else:
            document.add_paragraph(text)
    document.core_properties.title = "Acme Cloud Billing FAQ"
    document.save(str(path))


def build_support_guide(path: Path) -> None:
    """Write the sample support guide (PDF) to ``path``."""
    styles = getSampleStyleSheet()
    story = []
    for kind, text in SUPPORT_GUIDE:
        story.append(Paragraph(text, styles["Heading2" if kind == "h" else "BodyText"]))
        story.append(Spacer(1, 8))
    SimpleDocTemplate(str(path), pagesize=A4, title="Acme Cloud Customer Support Guide").build(story)


def main() -> None:
    """Generate the sample documents in docs/, skipping existing files unless --force is given."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out-dir", type=Path, default=Path(__file__).resolve().parent.parent / "docs")
    parser.add_argument("--force", action="store_true", help="Overwrite existing files")
    args = parser.parse_args()
    args.out_dir.mkdir(parents=True, exist_ok=True)
    for name, build in (("support-guide.pdf", build_support_guide), ("billing-faq.docx", build_billing_faq)):
        target = args.out_dir / name
        if target.exists() and not args.force:
            # Regenerating changes the file bytes (embedded timestamps), which the
            # indexer treats as a new version of the document.
            print(f"Skipped {target.name} (exists; use --force to overwrite)")
            continue
        build(target)
        print(f"Wrote {target.name}")


if __name__ == "__main__":
    main()
