import os
import base64
from email.message import EmailMessage
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from google.auth.transport.requests import Request
from googleapiclient.discovery import build

SCOPES = ["https://www.googleapis.com/auth/gmail.send"]

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CREDENTIALS_FILE = os.path.join(BASE_DIR, "credentials.json")
TOKEN_FILE = os.path.join(BASE_DIR, "token.json")


def get_gmail_service():
    creds = None

    if os.path.exists(TOKEN_FILE):
        creds = Credentials.from_authorized_user_file(TOKEN_FILE, SCOPES)

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            flow = InstalledAppFlow.from_client_secrets_file(
                CREDENTIALS_FILE, SCOPES
            )
            creds = flow.run_local_server(port=0)

        with open(TOKEN_FILE, "w") as token:
            token.write(creds.to_json())

    return build("gmail", "v1", credentials=creds)


def send_otp_email(receiver_email, otp):
    service = get_gmail_service()

    msg = EmailMessage()
    msg["To"] = receiver_email
    msg["Subject"] = "FLOWBANK - Password Reset OTP"
    msg.set_content(
        f"Your FLOWBANK password reset OTP is: {otp}\n"
        "This OTP is valid for 5 minutes."
    )

    encoded_message = base64.urlsafe_b64encode(
        msg.as_bytes()
    ).decode()

    service.users().messages().send(
        userId="me",
        body={"raw": encoded_message}
    ).execute()
def send_transaction_email(
    receiver_email, user_name, description,
    amount, category, transaction_date
):
    service = get_gmail_service()

    msg = EmailMessage()
    msg["To"] = receiver_email
    msg["Subject"] = f"FLOWBANK - {category} Transaction Alert"

    msg.set_content(f"""
Hello {user_name},

Your FLOWBANK transaction has been recorded successfully.

Transaction Details:
Type: {category}
Description: {description}
Amount: Rs. {amount:.2f}
Date: {transaction_date}
Status: Completed

Thank you for using FLOWBANK!

FLOWBANK Team
""")

    encoded_message = base64.urlsafe_b64encode(
        msg.as_bytes()
    ).decode()

    service.users().messages().send(
        userId="me",
        body={"raw": encoded_message}
    ).execute()
