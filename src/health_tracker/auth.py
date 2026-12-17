"""Google OAuth 2.0: one-time interactive login and credential loading.

Google does not allow Google Health scopes to be requested together with other
scopes, so there are two separate grants (two logins, two refresh tokens):

- HEALTH: read-only Google Health data   -> `health-tracker login`
- SHEETS: only the files this app creates -> `health-tracker login --sheets`

Credentials are looked up in this order:
1. Environment variables GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET and the grant's refresh
   token variable (this is how the scheduled GitHub Action authenticates);
2. the grant's local token file in `.secrets/`.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path

from google.auth.exceptions import RefreshError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials

from .config import SCOPES, SHEETS_SCOPES

TOKEN_URI = "https://oauth2.googleapis.com/token"


@dataclass(frozen=True)
class Grant:
    scopes: list[str]
    token_name: str  # file name inside .secrets/
    refresh_token_env: str
    login_command: str


HEALTH = Grant(SCOPES, "token.json", "GOOGLE_REFRESH_TOKEN", "health-tracker login")
SHEETS = Grant(
    SHEETS_SCOPES,
    "token_sheets.json",
    "GOOGLE_SHEETS_REFRESH_TOKEN",
    "health-tracker login --sheets",
)
ENV_VARS = ("GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", HEALTH.refresh_token_env)


class AuthError(RuntimeError):
    """Raised when we cannot obtain valid credentials; the message is user-facing."""


def login(client_secret_file: Path, token_file: Path, grant: Grant = HEALTH) -> Credentials:
    """Open the browser for Google's consent screen and store the resulting tokens."""
    # Imported lazily: only needed for the interactive login, never in CI.
    from google_auth_oauthlib.flow import InstalledAppFlow

    if not client_secret_file.exists():
        raise AuthError(
            f"Non trovo {client_secret_file}.\n"
            "Scarica il JSON del client OAuth da Google Cloud e salvalo lì "
            "(vedi docs/setup-google-cloud.md)."
        )

    # If the user unticks a permission, oauthlib would crash with a "Scope has changed"
    # warning; relax it and report missing scopes ourselves below.
    os.environ.setdefault("OAUTHLIB_RELAX_TOKEN_SCOPE", "1")
    flow = InstalledAppFlow.from_client_secrets_file(str(client_secret_file), grant.scopes)
    # access_type=offline -> we get a refresh token;
    # prompt=consent -> Google issues a new refresh token even if consent was given before.
    creds = flow.run_local_server(port=0, access_type="offline", prompt="consent")
    if not creds.refresh_token:
        raise AuthError("Google non ha restituito un refresh token. Riprova il login.")
    missing = missing_scopes(getattr(creds, "granted_scopes", None), grant.scopes)
    if missing:
        raise AuthError(
            "Nella schermata di Google non hai concesso tutti i permessi:\n  "
            + "\n  ".join(missing)
            + f"\nRilancia `{grant.login_command}` e spunta tutte le caselle."
        )

    _save_token(creds, token_file)
    return creds


def load_credentials(token_file: Path, grant: Grant = HEALTH) -> Credentials:
    """Return valid (refreshed) credentials from env vars or the local token file."""
    creds = _from_env(grant) or _from_file(token_file, grant)
    if creds is None:
        raise AuthError(
            f"Nessuna credenziale trovata. Esegui prima `{grant.login_command}` "
            "oppure imposta le variabili d'ambiente GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET "
            f"e {grant.refresh_token_env}."
        )

    if not creds.valid:
        try:
            creds.refresh(Request())
        except RefreshError as exc:
            raise AuthError(
                "Il refresh token non è più valido (scaduto o revocato).\n"
                "Se l'app su Google Cloud è in stato 'Testing', i token durano 7 giorni: "
                f"rilancia `{grant.login_command}` (vedi docs/setup-google-cloud.md)."
            ) from exc
        if not _from_env(grant):
            _save_token(creds, token_file)
    return creds


def missing_scopes(granted: list[str] | None, wanted: list[str] = SCOPES) -> list[str]:
    """Scopes we asked for but the user unticked on the consent screen."""
    if granted is None:  # unknown: assume fine, the API will answer 403 otherwise
        return []
    return sorted(set(wanted) - set(granted))


def _from_env(grant: Grant = HEALTH) -> Credentials | None:
    client_id = os.environ.get("GOOGLE_CLIENT_ID")
    client_secret = os.environ.get("GOOGLE_CLIENT_SECRET")
    refresh_token = os.environ.get(grant.refresh_token_env)
    if not (client_id and client_secret and refresh_token):
        return None
    return Credentials(
        token=None,
        refresh_token=refresh_token,
        client_id=client_id,
        client_secret=client_secret,
        token_uri=TOKEN_URI,
        scopes=grant.scopes,
    )


def _from_file(token_file: Path, grant: Grant = HEALTH) -> Credentials | None:
    if not token_file.exists():
        return None
    info = json.loads(token_file.read_text(encoding="utf-8"))
    return Credentials.from_authorized_user_info(info, grant.scopes)


def _save_token(creds: Credentials, token_file: Path) -> None:
    token_file.parent.mkdir(parents=True, exist_ok=True)
    token_file.write_text(creds.to_json(), encoding="utf-8")
    # The refresh token gives access to your data: readable by the owner only.
    token_file.chmod(0o600)
