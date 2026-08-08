"""Gmail reporting for real scraped leads only."""

from __future__ import annotations

import os
import smtplib
import time
from email.mime.application import MIMEApplication
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

import pandas as pd
from dotenv import load_dotenv


# ---------------------------------------------------------
# LOAD .ENV
# ---------------------------------------------------------

load_dotenv(override=True)


# ---------------------------------------------------------
# GMAIL CONFIGURATION
# ---------------------------------------------------------

def _get_gmail_config(
    recipient_email: str | None = None,
) -> tuple[str, str, str]:
    """
    Read Gmail configuration from .env.

    GMAIL_ACCOUNT   = email address used to SEND emails
    GMAIL_PASSWORD  = password/app password for that mailbox
    GMAIL_RECIPIENT = email address that receives the report
    """

    sender = (
        os.getenv("GMAIL_ACCOUNT") or ""
    ).strip()

    password = (
        os.getenv("GMAIL_PASSWORD") or ""
    ).replace(" ", "").strip()

    recipient = (
        recipient_email
        or os.getenv("GMAIL_RECIPIENT")
        or ""
    ).strip()

    return sender, password, recipient


# ---------------------------------------------------------
# CONVERT LEADS TO DATAFRAME
# ---------------------------------------------------------

def _leads_dataframe(
    leads: list[dict[str, str]] | pd.DataFrame,
) -> pd.DataFrame:

    if isinstance(leads, pd.DataFrame):
        return leads.copy()

    return pd.DataFrame(leads)


# ---------------------------------------------------------
# VALIDATE GMAIL CONFIG
# ---------------------------------------------------------

def _validate_gmail_config(
    sender: str,
    password: str,
    recipient: str,
) -> tuple[bool, str]:

    if not sender:
        return (
            False,
            "Gmail is not configured: GMAIL_ACCOUNT is missing in .env.",
        )

    if "@" not in sender:
        return (
            False,
            "GMAIL_ACCOUNT is not a valid email address.",
        )

    if not password:
        return (
            False,
            "Gmail is not configured: GMAIL_PASSWORD is missing in .env.",
        )

    if not recipient:
        return (
            False,
            "Gmail is not configured: GMAIL_RECIPIENT is missing in .env.",
        )

    if "@" not in recipient:
        return (
            False,
            "GMAIL_RECIPIENT is not a valid email address.",
        )

    return True, ""


# ---------------------------------------------------------
# TEST GMAIL CONFIGURATION
# ---------------------------------------------------------

def test_gmail_connection() -> tuple[bool, str]:
    """
    Test the configured SMTP mailbox.

    This does NOT send an email.
    It only checks whether the configured
    email/password can authenticate.
    """

    sender, password, recipient = _get_gmail_config()

    valid, error = _validate_gmail_config(
        sender,
        password,
        recipient,
    )

    if not valid:
        return False, error

    print("=" * 60)
    print("GMAIL CONFIGURATION TEST")
    print("=" * 60)
    print(f"Sender:    {sender}")
    print(f"Recipient: {recipient}")
    print("=" * 60)

    try:

        with smtplib.SMTP(
            "smtp.gmail.com",
            587,
            timeout=25,
        ) as server:

            server.ehlo()

            server.starttls()

            server.ehlo()

            server.login(
                sender,
                password,
            )

        return (
            True,
            f"Gmail connection successful for {sender}.",
        )

    except smtplib.SMTPAuthenticationError as exc:

        return (
            False,
            (
                "Gmail authentication failed. "
                "Check the email/password or App Password. "
                f"Details: {exc}"
            ),
        )

    except smtplib.SMTPException as exc:

        return (
            False,
            f"Gmail SMTP error: {exc}",
        )

    except Exception as exc:

        return (
            False,
            f"Gmail connection failed: "
            f"{type(exc).__name__}: {exc}",
        )


# ---------------------------------------------------------
# SEND EMAIL REPORT
# ---------------------------------------------------------

def send_email_report(
    leads: list[dict[str, str]] | pd.DataFrame,
    recipient_email: str | None = None,
) -> tuple[bool, str]:
    """
    Send the current real-lead scrape as a CSV attachment.

    Sender and password come ONLY from .env.
    """

    dataframe = _leads_dataframe(leads)

    if dataframe.empty:
        return (
            False,
            "No real leads were found, so no Gmail report was sent.",
        )

    # -----------------------------------------------------
    # LOAD CONFIG
    # -----------------------------------------------------

    sender, password, recipient = _get_gmail_config(
        recipient_email
    )

    # -----------------------------------------------------
    # VALIDATE CONFIG
    # -----------------------------------------------------

    valid, error = _validate_gmail_config(
        sender,
        password,
        recipient,
    )

    if not valid:
        return False, error

    # -----------------------------------------------------
    # DEBUG INFORMATION
    # -----------------------------------------------------

    print("=" * 60)
    print("GMAIL EMAIL SEND")
    print("=" * 60)
    print(f"FROM:    {sender}")
    print(f"TO:      {recipient}")
    print(f"LEADS:   {len(dataframe)}")
    print("=" * 60)

    # -----------------------------------------------------
    # CREATE EMAIL
    # -----------------------------------------------------

    lead_count = len(dataframe)

    message = MIMEMultipart()

    message["From"] = sender
    message["To"] = recipient

    message["Subject"] = (
        "TECH ABC DIGITAL AGENCY "
        f"real lead report - {lead_count} leads"
    )

    body = (
        "Attached is the current scrape containing "
        f"{lead_count} real public-web leads."
    )

    message.attach(
        MIMEText(
            body,
            "plain",
            "utf-8",
        )
    )

    # -----------------------------------------------------
    # CREATE CSV ATTACHMENT
    # -----------------------------------------------------

    csv_data = dataframe.to_csv(
        index=False
    ).encode("utf-8")

    attachment = MIMEApplication(
        csv_data,
        _subtype="csv",
    )

    filename = (
        f"real_leads_"
        f"{time.strftime('%Y%m%d_%H%M%S')}.csv"
    )

    attachment.add_header(
        "Content-Disposition",
        "attachment",
        filename=filename,
    )

    message.attach(attachment)

    # -----------------------------------------------------
    # SEND THROUGH SMTP
    # -----------------------------------------------------

    try:

        with smtplib.SMTP(
            "smtp.gmail.com",
            587,
            timeout=25,
        ) as server:

            # Identify ourselves
            server.ehlo()

            # Secure connection
            server.starttls()

            # Identify ourselves again after TLS
            server.ehlo()

            # Login using ONLY .env credentials
            server.login(
                sender,
                password,
            )

            # Send email
            refused = server.sendmail(
                sender,
                [recipient],
                message.as_string(),
            )

    except smtplib.SMTPAuthenticationError as exc:

        return (
            False,
            (
                "Gmail authentication failed. "
                "Make sure the agency mailbox allows SMTP "
                "authentication and that GMAIL_PASSWORD is correct. "
                f"Details: {exc}"
            ),
        )

    except smtplib.SMTPRecipientsRefused as exc:

        return (
            False,
            f"Gmail recipient was refused: {exc}",
        )

    except smtplib.SMTPException as exc:

        return (
            False,
            f"Gmail SMTP error: {exc}",
        )

    except Exception as exc:

        return (
            False,
            f"Gmail send failed: "
            f"{type(exc).__name__}: {exc}",
        )

    # -----------------------------------------------------
    # CHECK REFUSED RECIPIENTS
    # -----------------------------------------------------

    if refused:

        return (
            False,
            (
                "Gmail send failed. "
                f"SMTP refused recipients: {refused}"
            ),
        )

    # -----------------------------------------------------
    # SUCCESS
    # -----------------------------------------------------

    return (
        True,
        f"Gmail report sent successfully "
        f"from {sender} to {recipient}.",
    )


# ---------------------------------------------------------
# SIMPLE TEST
# ---------------------------------------------------------

if __name__ == "__main__":

    success, message = test_gmail_connection()

    print()
    print(message)

    if success:
        print()
        print("Gmail configuration is ready.")