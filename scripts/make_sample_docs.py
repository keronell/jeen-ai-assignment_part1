"""Generate the sample documents used in the README demo.

Usage:
    python scripts/make_sample_docs.py [--out-dir docs] [--force]

Writes docs/support-guide.pdf, docs/billing-faq.docx and docs/product-handbook.pdf.

Requires reportlab (listed in requirements-dev.txt). The generated PDFs use
real text wrapping, so each paragraph spans several lines in the PDF. That
exercises the paragraph-rebuilding logic in retrieval/clean.py. The handbook
adds page furniture, a picture, bulleted lists and a paragraph that crosses a
page break; the billing FAQ includes a table.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

SUPPORT_GUIDE = [
    ("h", "Acme Cloud Customer Support Guide"),
    ("h", "Signing In and Password Recovery"),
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
    (
        "table",
        [
            ["Plan", "Cancel within", "Refund"],
            ["Monthly", "48 hours of a renewal", "That month's charge in full"],
            ["Annual", "14 days of purchase", "The whole annual charge"],
            ["Annual", "After 14 days", "None; the plan stays active until the term ends"],
        ],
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


HANDBOOK_TITLE = "Acme Cloud Product Handbook"

# ("h", heading) | ("p", paragraph) | ("ul", [items]) | ("figure", caption)
PRODUCT_HANDBOOK = [
    ("title", HANDBOOK_TITLE),
    (
        "p",
        "This handbook explains how Acme Cloud workspaces are organised, who can do what inside "
        "them, how files are stored and protected, and where to turn when something goes wrong. "
        "It is written for workspace owners and administrators who set up the product for a team.",
    ),
    ("h", "Workspaces at a Glance"),
    (
        "p",
        "A workspace is the top-level container for everything your team creates. It holds "
        "projects, the people invited to work on them, and the shared storage that every project "
        "draws from. Billing, security settings and integrations are configured once per "
        "workspace and apply to all of its projects.",
    ),
    ("figure", "Figure 1. A workspace contains projects, members and shared storage."),
    ("h", "Roles and Permissions"),
    (
        "p",
        "Every member of a workspace has exactly one role. The role decides what the member can "
        "see and change, and an owner or administrator can change it at any time from the "
        "Members page.",
    ),
    (
        "ul",
        [
            "Owner: manages billing, can delete the workspace, and can transfer ownership.",
            "Administrator: invites and removes members, and changes security settings.",
            "Member: creates projects and edits any project they have been added to.",
            "Guest: views and comments on the projects shared with them, without editing.",
        ],
    ),
    ("h", "Storage, Versions and Backups"),
    (
        "p",
        "Each plan includes a fixed amount of shared storage, and the current usage is shown on "
        "the Storage page together with the largest projects. When usage passes ninety percent "
        "of the allowance, owners receive an email warning, and uploads are paused at one "
        "hundred percent until files are removed or the plan is upgraded.",
    ),
    (
        "p",
        "Every time a file is saved, the previous copy is kept as a version, so an accidental "
        "change can be undone from the file's History panel by choosing an earlier version and "
        "selecting Restore. Versions are kept for thirty days on the Starter plan and for one "
        "year on the Business plan, and they do not count towards the storage allowance. In "
        "addition to versions, the whole workspace is backed up every night to a separate "
        "region, and backups are retained for thirty-five days. A backup can only be restored "
        "by our support team, because restoring replaces the current state of every project in "
        "the workspace, so owners should first try restoring individual file versions, which is "
        "faster and affects nothing else. When a full restore is genuinely needed, for example "
        "after a member deleted a large number of projects, the owner opens a support request, "
        "names the date and time to return to, and confirms in writing that changes made after "
        "that moment will be lost. The restore normally completes within four hours, and every "
        "member receives an email once the workspace is available again.",
    ),
    ("h", "Integrations"),
    (
        "p",
        "Workspaces connect to the tools your team already uses. The calendar integration shows "
        "project deadlines in Google Calendar or Outlook, the chat integration posts a message to "
        "a Slack or Teams channel whenever a project changes status, and the storage integration "
        "links folders from Google Drive or OneDrive into a project without copying the files. "
        "Integrations are switched on by an administrator under Settings, Integrations, and each "
        "one asks for permission only to the data it needs.",
    ),
    (
        "p",
        "Developers can also use the public REST API to create projects, invite members and read "
        "the audit log from their own scripts. API keys are created per member, inherit that "
        "member's role, and can be revoked at any time. Requests are limited to six hundred per "
        "minute for each workspace, and a request over the limit receives HTTP status 429 with a "
        "header that says when to try again.",
    ),
    ("h", "Notifications"),
    (
        "p",
        "Members choose which events they hear about from the Notifications page in their "
        "profile. By default they receive an email when they are added to a project, when "
        "someone mentions them in a comment, and when a file they own is restored to an older "
        "version. A daily digest can replace individual emails for members who prefer fewer "
        "messages, and owners always receive billing and storage warnings, whatever their "
        "personal settings say.",
    ),
    ("h", "Security and Sign-in"),
    (
        "ul",
        [
            "Two-factor authentication can be required for every member of the workspace.",
            "Single sign-on with SAML is available on the Business plan.",
            "Idle sessions are signed out after twelve hours by default.",
            "The audit log records sign-ins, permission changes and deleted projects for a year.",
        ],
    ),
    ("h", "Exporting and Deleting Data"),
    (
        "p",
        "Owners can export the entire workspace from Settings, under Data export. The export is "
        "prepared in the background and a download link is emailed when it is ready; the link "
        "stays valid for seven days. Deleting a workspace is permanent after a fourteen-day grace "
        "period, during which the owner can still cancel the deletion from the same page.",
    ),
    ("h", "Troubleshooting"),
    (
        "p",
        "These checks cover missing projects, paused uploads, silent integrations, rejected "
        "two-factor codes and unwanted file changes, the five problems behind most support "
        "requests. Each one can be fixed by a member or an administrator in a few minutes.",
    ),
    (
        "ul",
        [
            "A member cannot see a project: check that they were added to it, not only to the workspace.",
            "Uploads fail with a storage warning: remove old files or upgrade the plan on the Storage page.",
            "An integration stopped posting: an administrator should reconnect it under Settings, Integrations.",
            "Two-factor codes are rejected: make sure the phone's clock is set automatically.",
            "A file looks wrong after an edit: open its History panel and restore the previous version.",
        ],
    ),
    (
        "p",
        "If a page loads slowly or not at all, open the status page linked at the bottom of the "
        "sign-in screen. It lists current incidents and planned maintenance for each region, and "
        "you can subscribe to updates by email so that you hear about an outage before your team "
        "starts reporting it. When the status page shows no incident, clear the browser cache, "
        "try a private window, and note the time and the exact error message before contacting "
        "support, because those details let the team find the request in the logs quickly.",
    ),
    ("h", "Getting Help"),
    (
        "p",
        "Support is available by chat and email from 08:00 to 20:00 on weekdays, and urgent "
        "issues on the Business plan, such as a workspace that cannot be reached, are answered "
        "around the clock. Include the workspace name and a short description of what you "
        "expected to happen, so the team can start investigating straight away.",
    ),
]


def _workspace_figure() -> "io.BytesIO":
    """A small raster diagram (no text) standing in for a product screenshot."""
    import io

    from PIL import Image, ImageDraw

    img = Image.new("RGB", (900, 360), "white")
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle((20, 20, 880, 340), radius=24, outline=(37, 99, 235), width=6)
    for i, colour in enumerate([(191, 219, 254), (187, 247, 208), (254, 215, 170)]):
        x = 60 + i * 200
        draw.rounded_rectangle((x, 70, x + 160, 190), radius=16, fill=colour, outline=(71, 85, 105), width=3)
    for i in range(4):
        cx = 120 + i * 120
        draw.ellipse((cx - 30, 230, cx + 30, 290), fill=(226, 232, 240), outline=(71, 85, 105), width=3)
    draw.rounded_rectangle((680, 70, 840, 290), radius=16, fill=(241, 245, 249), outline=(71, 85, 105), width=3)
    for y in (110, 160, 210, 250):
        draw.line((700, y, 820, y), fill=(148, 163, 184), width=6)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)
    return buf


def build_product_handbook(path: Path) -> None:
    """Write the multi-page sample handbook (PDF) to ``path``.

    It has a running header and a page-number footer on every page, a picture
    with a caption, bulleted lists, and a long paragraph that crosses a page
    break, so extraction has real page furniture and structure to deal with.
    """
    from reportlab.lib.units import cm
    from reportlab.platypus import Image, ListFlowable, ListItem

    styles = getSampleStyleSheet()
    styles["Heading2"].keepWithNext = True  # never strand a heading at the bottom of a page

    def furniture(canvas, doc):
        canvas.saveState()
        canvas.setFont("Helvetica", 9)
        canvas.drawString(2 * cm, A4[1] - 1.5 * cm, f"{HANDBOOK_TITLE} - Version 3.2")
        canvas.drawRightString(A4[0] - 2 * cm, 1.5 * cm, f"Page {doc.page}")
        canvas.restoreState()

    story = []
    for kind, content in PRODUCT_HANDBOOK:
        if kind == "title":
            story.append(Paragraph(content, styles["Title"]))
        elif kind == "h":
            story.append(Paragraph(content, styles["Heading2"]))
        elif kind == "p":
            story.append(Paragraph(content, styles["BodyText"]))
        elif kind == "ul":
            story.append(ListFlowable(
                [ListItem(Paragraph(item, styles["BodyText"])) for item in content],
                bulletType="bullet", start="•", leftIndent=14,
            ))
        elif kind == "figure":
            story.append(Image(_workspace_figure(), width=14 * cm, height=14 * cm * 360 / 900))
            story.append(Paragraph(content, styles["Italic"]))
        if kind != "h":  # a spacer after a heading would break keepWithNext
            story.append(Spacer(1, 8))
    SimpleDocTemplate(
        str(path), pagesize=A4, title=HANDBOOK_TITLE, topMargin=2.5 * cm, bottomMargin=2.5 * cm,
    ).build(story, onFirstPage=furniture, onLaterPages=furniture)


def build_billing_faq(path: Path) -> None:
    """Write the sample billing FAQ (DOCX) to ``path``."""
    import docx

    document = docx.Document()
    for kind, content in BILLING_FAQ:
        if kind == "title":
            document.add_heading(content, level=0)
        elif kind == "h":
            document.add_heading(content, level=2)
        elif kind == "table":
            table = document.add_table(rows=len(content), cols=len(content[0]))
            table.style = "Table Grid"
            for row, values in zip(table.rows, content):
                for cell, value in zip(row.cells, values):
                    cell.text = value
        else:
            document.add_paragraph(content)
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
    builders = (
        ("support-guide.pdf", build_support_guide),
        ("billing-faq.docx", build_billing_faq),
        ("product-handbook.pdf", build_product_handbook),
    )
    for name, build in builders:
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
