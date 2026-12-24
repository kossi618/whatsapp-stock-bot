# whatsapp-stock-bot

Bot WhatsApp de gestion de stock et de commandes en **Python 3.13**, **Flask** et **SQLite**, conçu pour un suivi local fiable (transactions `BEGIN IMMEDIATE`, vérification de signature Meta, contrôle d'accès admin et export CSV).

## Architecture

```text
C:\Users\Lembo\Documents\whatsapp-stock-bot
├── app/
│   ├── __init__.py
│   ├── db.py                  # Connexion SQLite (get_connection)
│   ├── routes/
│   │   └── webhook.py         # Blueprint Flask (/webhook/whatsapp)
│   └── services/
│       └── inventory.py       # Logique métier : stock, commandes, paiements, CSV
├── data/
│   └── exports/               # Exports CSV (ignorés par Git)
├── tests/
│   ├── test_bot_parser.py
│   ├── test_inventory.py
│   └── test_webhook_security.py
├── .env.example
├── .gitignore
└── README.md


Variables d'environnementCopier .env.example vers .env (jamais versionné) :VariableRôleExempleWHATSAPP_APP_SECRETClé HMAC SHA-256 pour X-Hub-Signature-256change-me-meta-secretADMIN_PHONESNuméros autorisés aux commandes admin (séparés par virgules)22890000001,33612345678DATABASE_PATHChemin du fichier SQLite localdata/stock.sqlite3

Installation et tests
cd C:\Users\Lembo\Documents\whatsapp-stock-bot
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env

# Sous Windows PowerShell, utiliser python -m pytest
python -m pytest -v

Pour cibler un fichier de test :
python -m pytest -v tests/test_inventory.py
python -m pytest -v tests/test_webhook_security.py
<ElicitationsGroup message="Pour clore la V1 proprement :">
  <Elicitation label="Préparer le commit et push Git" query="Donne la séquence exacte de commandes Git pour nettoyer tests/tests, vérifier git status et pousser la V1 sécurisée sur origin/main."/>
  <Elicitation label="Auditer app/db.py et transactions" query="Vérifie les bonnes pratiques SQLite pour get_connection(db_path) (busy_timeout, WAL, row_factory) avec BEGIN IMMEDIATE dans whatsapp-stock-bot."/>
  <Elicitation label="Ajouter .env.example complet" query="Propose un fichier .env.example complet et minimal pour whatsapp-stock-bot avec WHATSAPP_APP_SECRET, ADMIN_PHONES et DATABASE_PATH."/>
</ElicitationsGroup>