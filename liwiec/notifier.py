"""
Email notifications for new listings.

Requires env vars:
  GMAIL_USER         — your Gmail address
  GMAIL_APP_PASSWORD — Gmail App Password (not your main password)
  NOTIFY_EMAIL       — recipient address(es), comma-separated for multiple
                       e.g. "jan@gmail.com,anna@gmail.com"
"""
import os
import smtplib
import sys
import time
from html import escape
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

import pandas as pd


def _get_cfg():
    return {
        "user":     os.environ.get("GMAIL_USER", "").strip(),
        "password": os.environ.get("GMAIL_APP_PASSWORD", "").strip(),
        "to":       os.environ.get("NOTIFY_EMAIL", "").strip(),
    }


def _connect_ssl() -> smtplib.SMTP:
    return smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=30)


def _connect_starttls() -> smtplib.SMTP:
    smtp = smtplib.SMTP("smtp.gmail.com", 587, timeout=30)
    smtp.starttls()
    return smtp


def _with_gmail(cfg: dict, action=None) -> bool:
    """Log in to Gmail and run action(smtp), trying both ports before giving up."""
    for attempt, connect in enumerate((_connect_ssl, _connect_starttls, _connect_ssl)):
        if attempt:
            time.sleep(5 * attempt)
        stage = "połączenie"
        try:
            with connect() as smtp:
                stage = "logowanie"
                smtp.login(cfg["user"], cfg["password"])
                if action:
                    stage = "wysyłka"
                    action(smtp)
                    stage = "zakończenie"
            return True
        except smtplib.SMTPAuthenticationError as e:
            print(f"Email error ({stage}): Gmail odrzucił hasło aplikacji, kod {e.smtp_code}")
            return False
        except Exception as e:
            print(f"Email error ({stage}): {type(e).__name__}: {e}")
            if stage == "zakończenie":     # already accepted, do not send twice
                return True
    if stage == "logowanie":
        print("Gmail zrywa połączenie przy logowaniu. Sprawdź GMAIL_USER i wygeneruj nowe hasło aplikacji.")
    return False


def _build_html(new_df: pd.DataFrame) -> str:
    rows_html = ""
    for _, r in new_df.iterrows():
        cena = (
            f"{int(r['cena_pln']):,} PLN".replace(",", " ")
            if pd.notna(r.get("cena_pln")) else "—"
        )
        pow_ = (
            f"{int(r['powierzchnia_m2'])} m²"
            if pd.notna(r.get("powierzchnia_m2")) else "—"
        )
        rows_html += f"""
        <tr>
          <td style="padding:8px;border-bottom:1px solid #eee">
            <a href="{escape(str(r.get('url', '')))}" style="color:#1565C0;font-weight:600">
              {escape(str(r.get('tytul', ''))[:70])}
            </a><br>
            <span style="font-size:12px;color:#666">
              📍 {escape(str(r.get('miejscowosc', '')))} &nbsp;·&nbsp;
              {escape(str(r.get('zrodlo', '')))} &nbsp;·&nbsp;
              {escape(str(r.get('odcinek', '')))}
            </span>
          </td>
          <td style="padding:8px;border-bottom:1px solid #eee;white-space:nowrap">
            <b>{cena}</b>
          </td>
          <td style="padding:8px;border-bottom:1px solid #eee;white-space:nowrap">
            {pow_}
          </td>
        </tr>"""

    return f"""
    <html><body style="font-family:sans-serif;color:#222;max-width:700px;margin:auto">
      <h2 style="color:#1565C0">🌊 Nowe działki nad Liwcem</h2>
      <p>Znaleziono <b>{len(new_df)}</b> nowych ogłoszeń od ostatniego sprawdzenia.</p>
      <table style="width:100%;border-collapse:collapse">
        <thead>
          <tr style="background:#e3f2fd">
            <th style="padding:8px;text-align:left">Ogłoszenie</th>
            <th style="padding:8px;text-align:left">Cena</th>
            <th style="padding:8px;text-align:left">Pow.</th>
          </tr>
        </thead>
        <tbody>{rows_html}</tbody>
      </table>
      <p style="font-size:12px;color:#999;margin-top:24px">
        Wygenerowano automatycznie przez aplikację Działki nad Liwcem.
      </p>
    </body></html>"""


def send_new_listings(new_df: pd.DataFrame) -> bool:
    """
    Send email digest of new listings.
    Returns True on success, False if config missing or send failed.
    """
    if new_df.empty:
        return True

    cfg = _get_cfg()
    if not all(cfg.values()):
        return False

    # Support comma-separated list of recipients
    recipients = [a.strip() for a in cfg["to"].split(",") if a.strip()]

    msg = MIMEMultipart("alternative")
    msg["Subject"] = f"🌊 {len(new_df)} nowych działek nad Liwcem"
    msg["From"]    = cfg["user"]
    msg["To"]      = ", ".join(recipients)
    msg.attach(MIMEText(_build_html(new_df), "html", "utf-8"))

    return _with_gmail(cfg, lambda smtp: smtp.sendmail(cfg["user"], recipients, msg.as_string()))


def email_configured() -> bool:
    cfg = _get_cfg()
    return all(cfg.values())


if __name__ == "__main__":      # python -m liwiec.notifier: check the login, send nothing
    ok = email_configured() and _with_gmail(_get_cfg())
    print("✓ Logowanie do Gmaila działa." if ok else "✗ Logowanie do Gmaila nie działa.")
    sys.exit(not ok)
