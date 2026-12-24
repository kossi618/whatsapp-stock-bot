import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

try:
    from dotenv import load_dotenv

    load_dotenv(Path(__file__).resolve().parent / ".env")
except ImportError:
    pass

WEBHOOK_URL = os.getenv("WEBHOOK_URL", "http://127.0.0.1:5000/webhook")
ADMIN_PHONE = os.getenv("ADMIN_PHONE", "22890000000")
CLIENT_PHONE = "22899998888"


def build_whatsapp_payload(sender: str, text: str, message_id: str) -> dict:
    """Reproduit la structure JSON envoyée par Meta pour un message texte."""
    return {
        "object": "whatsapp_business_account",
        "entry": [
            {
                "id": "WHATSAPP_BUSINESS_ACCOUNT_ID",
                "changes": [
                    {
                        "field": "messages",
                        "value": {
                            "messaging_product": "whatsapp",
                            "metadata": {
                                "display_phone_number": "15550199999",
                                "phone_number_id": "PHONE_NUMBER_ID",
                            },
                            "contacts": [
                                {
                                    "profile": {"name": "Test Stock"},
                                    "wa_id": sender,
                                }
                            ],
                            "messages": [
                                {
                                    "from": sender,
                                    "id": message_id,
                                    "timestamp": str(int(time.time())),
                                    "type": "text",
                                    "text": {"body": text},
                                }
                            ],
                        },
                    }
                ],
            }
        ],
    }


def send_message(text: str, sender: str = ADMIN_PHONE, idx: int = 1) -> None:
    payload = build_whatsapp_payload(sender, text, f"wamid.local.{idx}.{int(time.time())}")
    data = json.dumps(payload).encode("utf-8")

    req = urllib.request.Request(
        WEBHOOK_URL,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    role = "ADMIN" if sender == ADMIN_PHONE else "CLIENT"
    print(f"\n[{idx}] ({role}) Envoi de : {text!r} (from {sender})")
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            body = resp.read().decode("utf-8", errors="replace")
            print(f"    -> HTTP {resp.status} | Réponse : {body or '<vide>'}")
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace")
        print(f"    -> HTTP {e.code} | Réponse : {body or '<vide>'}")
    except urllib.error.URLError as e:
        print(f"    -> Échec connexion ({WEBHOOK_URL}) : {e.reason}")
        sys.exit(1)


def main() -> None:
    # Mode unitaire : python test_local.py "restock COQ-IP13 5"
    if len(sys.argv) > 1:
        send_message(" ".join(sys.argv[1:]), sender=ADMIN_PHONE, idx=1)
        return

    scenario = [
        (ADMIN_PHONE, "menu"),
        (ADMIN_PHONE, "catalogue"),
        (ADMIN_PHONE, "stock chargeur"),
        (ADMIN_PHONE, "alertes"),
        (CLIENT_PHONE, "commandes"),
        (CLIENT_PHONE, "commander COQ-IP13 1"),
        (ADMIN_PHONE, "restock COQ-IP13 5"),
        (CLIENT_PHONE, "commander COQ-IP13 2"),
        (ADMIN_PHONE, "commandes"),
        (ADMIN_PHONE, "payer 4"),
        (ADMIN_PHONE, "export"),
        (ADMIN_PHONE, "commande inconnue"),
    ]
    for i, (sender, msg) in enumerate(scenario, start=1):
        send_message(msg, sender=sender, idx=i)
        time.sleep(0.3)


if __name__ == "__main__":
    main()