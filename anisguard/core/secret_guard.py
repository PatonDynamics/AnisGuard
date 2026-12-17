"""Consolidated 45-pattern linear-time Secret & PII redaction guard for AnisGuard.

Single source of truth shared across hook capture, doctor support bundles,
and memory checkpoint ingestion. All patterns avoid nested quantifiers so
untrusted hook or transcript payloads remain strictly linear-time (ReDoS-safe).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class SecretRule:
    """One linear-time secret or PII detection/redaction rule."""

    rule_id: str
    category: str
    pattern: re.Pattern[str]
    replacement: str
    is_pii: bool = False
    requires_luhn: bool = False


def _luhn_valid(raw_digits: str) -> bool:
    digits = [int(ch) for ch in raw_digits if ch.isdigit()]
    if not 13 <= len(digits) <= 19:
        return False
    if len(set(digits)) == 1:
        return False
    total = 0
    parity = len(digits) % 2
    for idx, val in enumerate(digits):
        if idx % 2 == parity:
            val *= 2
            if val > 9:
                val -= 9
        total += val
    return total % 10 == 0


_PEM_DASHES = "-" * 5

# 45 categorized linear-time patterns (38 credential/secret/financial + 7 PII/auth).
SECRET_RULES: tuple[SecretRule, ...] = (
    # --- Cloud & Infrastructure (10) ---
    SecretRule(
        "aws_access_key_id",
        "cloud",
        re.compile(r"\b(?:AKIA|ASIA|AIDA|AROA)[0-9A-Z]{16}\b"),
        "[REDACTED_AWS_KEY]",
    ),
    SecretRule(
        "aws_secret_access_key",
        "cloud",
        re.compile(
            r"(?i)\b(aws_secret_access_key\s*[:=]\s*['\"]?)[A-Za-z0-9/+=]{40}\b"
        ),
        r"\1[REDACTED_AWS_SECRET]",
    ),
    SecretRule(
        "gcp_api_key",
        "cloud",
        re.compile(r"\bAIza[0-9A-Za-z_-]{20,45}\b"),
        "[REDACTED_GOOGLE_KEY]",
    ),
    SecretRule(
        "gcp_service_account_key",
        "cloud",
        re.compile(
            rf'"private_key"\s*:\s*"{_PEM_DASHES}BEGIN PRIVATE KEY{_PEM_DASHES}[^"]{{20,4096}}"'
        ),
        '"private_key":"[REDACTED_GCP_PRIVATE_KEY]"',
    ),
    SecretRule(
        "azure_storage_key",
        "cloud",
        re.compile(r"(?i)\b(AccountKey=)[A-Za-z0-9+/]{40,90}={0,2}"),
        r"\1[REDACTED_AZURE_KEY]",
    ),
    SecretRule(
        "azure_sas_signature",
        "cloud",
        re.compile(r"(?i)([?&]sig=)[A-Za-z0-9%+/=_-]{24,128}"),
        r"\1[REDACTED_AZURE_SAS]",
    ),
    SecretRule(
        "cloudflare_api_token",
        "cloud",
        re.compile(
            r"(?i)\b(cloudflare[_-]?api[_-]?token\s*[:=]\s*['\"]?)[A-Za-z0-9_-]{32,64}"
        ),
        r"\1[REDACTED_CF_TOKEN]",
    ),
    SecretRule(
        "digitalocean_token",
        "cloud",
        re.compile(r"\bdo[por]_v1_[0-9a-f]{64}\b"),
        "[REDACTED_DO_TOKEN]",
    ),
    SecretRule(
        "heroku_api_key",
        "cloud",
        re.compile(
            r"(?i)\b(heroku[_-]?api[_-]?key\s*[:=]\s*['\"]?)[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b"
        ),
        r"\1[REDACTED_HEROKU_KEY]",
    ),
    SecretRule(
        "hashicorp_vault_token",
        "cloud",
        re.compile(r"\bhv[sbr]\.[A-Za-z0-9_-]{20,120}\b"),
        "[REDACTED_VAULT_TOKEN]",
    ),
    # --- VCS & Package Registries (9) ---
    SecretRule(
        "github_pat",
        "vcs",
        re.compile(r"\bghp_[A-Za-z0-9]{16,80}\b"),
        "[REDACTED_GITHUB_TOKEN]",
    ),
    SecretRule(
        "github_oauth",
        "vcs",
        re.compile(r"\bgho_[A-Za-z0-9]{16,80}\b"),
        "[REDACTED_GITHUB_TOKEN]",
    ),
    SecretRule(
        "github_user_token",
        "vcs",
        re.compile(r"\bghu_[A-Za-z0-9]{16,80}\b"),
        "[REDACTED_GITHUB_TOKEN]",
    ),
    SecretRule(
        "github_server_token",
        "vcs",
        re.compile(r"\bghs_[A-Za-z0-9]{16,80}\b"),
        "[REDACTED_GITHUB_TOKEN]",
    ),
    SecretRule(
        "github_refresh_token",
        "vcs",
        re.compile(r"\bghr_[A-Za-z0-9]{16,80}\b"),
        "[REDACTED_GITHUB_TOKEN]",
    ),
    SecretRule(
        "github_fine_grained",
        "vcs",
        re.compile(r"\bgithub_pat_[A-Za-z0-9_]{22,100}\b"),
        "[REDACTED_GITHUB_TOKEN]",
    ),
    SecretRule(
        "gitlab_pat",
        "vcs",
        re.compile(r"\bglpat-[A-Za-z0-9_-]{20,64}\b"),
        "[REDACTED_GITLAB_TOKEN]",
    ),
    SecretRule(
        "npm_access_token",
        "vcs",
        re.compile(r"\bnpm_[A-Za-z0-9]{24,64}\b"),
        "[REDACTED_NPM_TOKEN]",
    ),
    SecretRule(
        "pypi_upload_token",
        "vcs",
        re.compile(r"\bpypi-AgEIcHlwaS5vcmc[A-Za-z0-9_-]{24,180}\b"),
        "[REDACTED_PYPI_TOKEN]",
    ),
    # --- Model & SaaS API Keys (10) ---
    SecretRule(
        "sk_prefixed_api_key",
        "saas",
        re.compile(r"\b(?:sk|pk)-(?:proj-|ant-|live-|test-)?[A-Za-z0-9_-]{12,120}\b"),
        "[REDACTED_API_KEY]",
    ),
    SecretRule(
        "stripe_restricted_key",
        "saas",
        re.compile(r"\b[sr]k_(?:live|test)_[A-Za-z0-9]{16,99}\b"),
        "[REDACTED_STRIPE_KEY]",
    ),
    SecretRule(
        "huggingface_token",
        "saas",
        re.compile(r"\bhf_[A-Za-z0-9]{24,64}\b"),
        "[REDACTED_HF_TOKEN]",
    ),
    SecretRule(
        "replicate_token",
        "saas",
        re.compile(r"\br8_[A-Za-z0-9]{24,64}\b"),
        "[REDACTED_REPLICATE_TOKEN]",
    ),
    SecretRule(
        "slack_token",
        "saas",
        re.compile(r"\bxox[baprs]-[0-9]{8,16}-[0-9A-Za-z-]{12,64}\b"),
        "[REDACTED_SLACK_TOKEN]",
    ),
    SecretRule(
        "slack_webhook",
        "saas",
        re.compile(
            r"https://hooks\.slack\.com/services/T[A-Z0-9]{6,16}/B[A-Z0-9]{6,16}/[A-Za-z0-9]{16,40}"
        ),
        "[REDACTED_SLACK_WEBHOOK]",
    ),
    SecretRule(
        "discord_webhook",
        "saas",
        re.compile(
            r"https://(?:ptb\.|canary\.)?discord(?:app)?\.com/api/webhooks/[0-9]{16,22}/[A-Za-z0-9_-]{40,90}"
        ),
        "[REDACTED_DISCORD_WEBHOOK]",
    ),
    SecretRule(
        "sendgrid_api_key",
        "saas",
        re.compile(r"\bSG\.[A-Za-z0-9_-]{16,32}\.[A-Za-z0-9_-]{32,64}\b"),
        "[REDACTED_SENDGRID_KEY]",
    ),
    SecretRule(
        "twilio_api_key",
        "saas",
        re.compile(r"\bSK[0-9a-fA-F]{32}\b"),
        "[REDACTED_TWILIO_KEY]",
    ),
    SecretRule(
        "mailgun_api_key",
        "saas",
        re.compile(r"\bkey-[0-9a-f]{32}\b"),
        "[REDACTED_MAILGUN_KEY]",
    ),
    # --- Crypto, Auth & Database Credentials (9) ---
    SecretRule(
        "pem_private_key",
        "crypto",
        re.compile(
            rf"{_PEM_DASHES}BEGIN [A-Z0-9 ]*PRIVATE KEY{_PEM_DASHES}[\s\S]{{1,16384}}?"
            rf"{_PEM_DASHES}END [A-Z0-9 ]*PRIVATE KEY{_PEM_DASHES}"
        ),
        "[REDACTED_PRIVATE_KEY]",
    ),
    SecretRule(
        "openssh_private_key",
        "crypto",
        re.compile(
            rf"{_PEM_DASHES}BEGIN OPENSSH PRIVATE KEY{_PEM_DASHES}[\s\S]{{1,16384}}?"
            rf"{_PEM_DASHES}END OPENSSH PRIVATE KEY{_PEM_DASHES}"
        ),
        "[REDACTED_PRIVATE_KEY]",
    ),
    SecretRule(
        "pgp_private_key",
        "crypto",
        re.compile(
            rf"{_PEM_DASHES}BEGIN PGP PRIVATE KEY BLOCK{_PEM_DASHES}[\s\S]{{1,16384}}?"
            rf"{_PEM_DASHES}END PGP PRIVATE KEY BLOCK{_PEM_DASHES}"
        ),
        "[REDACTED_PRIVATE_KEY]",
    ),
    SecretRule(
        "jwt_token",
        "auth",
        re.compile(
            r"\beyJ[A-Za-z0-9_-]{10,512}\.eyJ[A-Za-z0-9_-]{10,1024}\.[A-Za-z0-9_-]{16,512}\b"
        ),
        "[REDACTED_JWT]",
    ),
    SecretRule(
        "url_basic_auth",
        "auth",
        re.compile(r"\b(https?://)([^/\s:@]{1,64}):([^/\s@]{3,128})@"),
        r"\1\2:[REDACTED]@",
    ),
    SecretRule(
        "database_conn_uri",
        "auth",
        re.compile(
            r"\b((?:postgres(?:ql)?|mysql|mariadb|mongodb(?:\+srv)?|rediss?|amqp)://)([^/\s:@]{1,64}):([^/\s@]{3,128})@"
        ),
        r"\1\2:[REDACTED]@",
    ),
    SecretRule(
        "bearer_token",
        "auth",
        re.compile(r"(?i)\b(bearer\s+)[A-Za-z0-9._~+/=-]{12,256}"),
        r"\1[REDACTED_TOKEN]",
    ),
    SecretRule(
        "basic_auth_header",
        "auth",
        re.compile(r"(?i)\b(basic\s+)[A-Za-z0-9+/]{16,256}={0,2}"),
        r"\1[REDACTED_BASIC_AUTH]",
    ),
    SecretRule(
        "cookie_secret_header",
        "auth",
        re.compile(r"(?i)\b((?:set-)?cookie\s*:\s*[^;\r\n=]{1,40}=)[^;\r\n]{12,256}"),
        r"\1[REDACTED_COOKIE]",
    ),
    # --- Generic assignments & Financial/PII (7) ---
    SecretRule(
        "generic_secret_assignment",
        "auth",
        re.compile(
            r"(?i)\b(api[_-]?key|secret[_-]?key|client[_-]?secret|access[_-]?token|"
            r"refresh[_-]?token|auth[_-]?token|private[_-]?key|password|passwd|secret)"
            r"(['\"]?\s*[:=]\s*['\"]?)([^\s'\",;}{]{8,160})"
        ),
        r"\1\2[REDACTED]",
    ),
    SecretRule(
        "credit_card_luhn",
        "financial",
        re.compile(r"\b(?:\d[ -]?){13,19}\b"),
        "[REDACTED_CARD]",
        is_pii=False,
        requires_luhn=True,
    ),
    SecretRule(
        "us_ssn",
        "pii",
        re.compile(r"\b(?!000|666|9\d\d)\d{3}-(?!00)\d{2}-(?!0000)\d{4}\b"),
        "[REDACTED_SSN]",
        is_pii=True,
    ),
    SecretRule(
        "iban_number",
        "financial",
        re.compile(r"\b[A-Z]{2}\d{2}[A-Z0-9]{11,30}\b"),
        "[REDACTED_IBAN]",
        is_pii=False,
    ),
    SecretRule(
        "labelled_national_id",
        "pii",
        re.compile(
            r"(?i)\b((?:tfn|tax[_-]?file[_-]?number|medicare|passport|national[_-]?id)\s*[:=]\s*['\"]?)[A-Za-z0-9 -]{6,24}"
        ),
        r"\1[REDACTED_ID]",
        is_pii=True,
    ),
    SecretRule(
        "email_address",
        "pii",
        re.compile(r"\b[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9.-]{1,128}\.[A-Za-z]{2,16}\b"),
        "[REDACTED_EMAIL]",
        is_pii=True,
    ),
    SecretRule(
        "intl_phone_number",
        "pii",
        re.compile(
            r"(?<!\w)\+[1-9]\d{1,2}[\s.-]?\(?\d{2,4}\)?[\s.-]?\d{3,4}[\s.-]?\d{3,4}\b"
        ),
        "[REDACTED_PHONE]",
        is_pii=True,
    ),
)

assert len(SECRET_RULES) == 45, f"Expected 45 secret rules, got {len(SECRET_RULES)}"

_ALREADY_REDACTED_RE = re.compile(r"^\[REDACTED(?:_[A-Z0-9_]+)?\]$")
_DOTTED_CODE_REF_RE = re.compile(
    r"^[A-Za-z_][A-Za-z0-9_]{0,23}(?:\.[A-Za-z_][A-Za-z0-9_]{0,23})+$"
)
_ENV_PLACEHOLDER_RE = re.compile(
    r"^(?:\$\{?[A-Za-z_][A-Za-z0-9_]*\}?|<[A-Za-z0-9_.-]+>)$"
)


def _is_non_secret_code_expr(sep: str, val: str) -> bool:
    if _ALREADY_REDACTED_RE.match(val) or _ENV_PLACEHOLDER_RE.match(val):
        return True
    is_quoted = sep.rstrip().endswith(("'", '"'))
    if is_quoted:
        return False
    if any(ch in val for ch in ("(", ")", "[", "]")):
        return True
    return bool(_DOTTED_CODE_REF_RE.match(val))


_IBAN_COUNTRY_LENGTHS: dict[str, int] = {
    "AD": 24,
    "AE": 23,
    "AL": 28,
    "AT": 20,
    "AZ": 28,
    "BA": 20,
    "BE": 16,
    "BG": 22,
    "BH": 22,
    "BR": 29,
    "BY": 28,
    "CH": 21,
    "CR": 22,
    "CY": 28,
    "CZ": 24,
    "DE": 22,
    "DK": 18,
    "DO": 28,
    "EE": 20,
    "ES": 24,
    "FI": 18,
    "FO": 18,
    "FR": 27,
    "GB": 22,
    "GE": 22,
    "GI": 23,
    "GL": 18,
    "GR": 27,
    "GT": 28,
    "HR": 21,
    "HU": 28,
    "IE": 22,
    "IL": 23,
    "IS": 26,
    "IT": 27,
    "JO": 30,
    "KW": 30,
    "KZ": 20,
    "LB": 28,
    "LC": 32,
    "LI": 21,
    "LT": 20,
    "LU": 20,
    "LV": 21,
    "MC": 27,
    "MD": 24,
    "ME": 22,
    "MK": 19,
    "MR": 27,
    "MT": 31,
    "MU": 30,
    "NL": 18,
    "NO": 15,
    "PK": 24,
    "PL": 28,
    "PS": 29,
    "PT": 25,
    "QA": 29,
    "RO": 24,
    "RS": 22,
    "SA": 24,
    "SE": 24,
    "SI": 19,
    "SK": 24,
    "SM": 27,
    "TN": 24,
    "TR": 26,
    "UA": 29,
    "VG": 24,
    "XK": 20,
}


def _iban_valid(raw: str) -> bool:
    """Validate ISO-13616 IBAN country length + mod-97 checksum."""
    code = raw.upper()
    expected_len = _IBAN_COUNTRY_LENGTHS.get(code[:2])
    if expected_len is None or len(code) != expected_len:
        return False
    rearranged = code[4:] + code[:4]
    rem = 0
    for ch in rearranged:
        if "0" <= ch <= "9":
            rem = (rem * 10 + (ord(ch) - 48)) % 97
        elif "A" <= ch <= "Z":
            val = ord(ch) - 55
            rem = (rem * 100 + val) % 97
        else:
            return False
    return rem == 1


def _apply_luhn_rule(text: str, rule: SecretRule) -> tuple[str, bool]:
    matched = False

    def _luhn_sub(m: re.Match[str]) -> str:
        nonlocal matched
        raw = m.group(0)
        digits_only = "".join(ch for ch in raw if ch.isdigit())
        if not _luhn_valid(digits_only) or not digits_only.startswith(
            ("34", "37", "4", "5", "6")
        ):
            return raw
        matched = True
        return rule.replacement

    return rule.pattern.sub(_luhn_sub, text), matched


def _apply_iban_rule(text: str, rule: SecretRule) -> tuple[str, bool]:
    matched = False

    def _iban_sub(m: re.Match[str]) -> str:
        nonlocal matched
        raw = m.group(0)
        if not _iban_valid(raw):
            return raw
        matched = True
        return rule.replacement

    return rule.pattern.sub(_iban_sub, text), matched


def _apply_generic_secret_rule(text: str, rule: SecretRule) -> tuple[str, bool]:
    matched = False

    def _generic_sub(m: re.Match[str]) -> str:
        nonlocal matched
        if _is_non_secret_code_expr(m.group(2), m.group(3)):
            return m.group(0)
        matched = True
        return f"{m.group(1)}{m.group(2)}[REDACTED]"

    return rule.pattern.sub(_generic_sub, text), matched


def _apply_rule(text: str, rule: SecretRule) -> tuple[str, bool]:
    if rule.requires_luhn:
        return _apply_luhn_rule(text, rule)
    if rule.rule_id == "iban_number":
        return _apply_iban_rule(text, rule)
    if rule.rule_id == "generic_secret_assignment":
        return _apply_generic_secret_rule(text, rule)
    out, count = rule.pattern.subn(rule.replacement, text)
    return out, count > 0


def redact_secrets(
    text: str,
    *,
    include_pii: bool = False,
) -> tuple[str, list[str]]:
    """Redact matched secrets (and optional PII) returning `(cleaned_text, rule_ids)`."""
    if not isinstance(text, str) or not text:
        return "", []
    cleaned = text
    hits: list[str] = []
    for rule in SECRET_RULES:
        if rule.is_pii and not include_pii:
            continue
        cleaned, did_match = _apply_rule(cleaned, rule)
        if did_match:
            hits.append(rule.rule_id)
    return cleaned, hits


def redact_text(text: str, *, include_pii: bool = False) -> str:
    """Return secret-redacted text (convenience wrapper)."""
    cleaned, _ = redact_secrets(text, include_pii=include_pii)
    return cleaned


def scan_secrets(text: str, *, include_pii: bool = False) -> list[str]:
    """Read-only scan returning matched rule IDs without echoing secret values."""
    _, hits = redact_secrets(text, include_pii=include_pii)
    return hits


def _merge_rule_hits(target: list[str], extra: list[str]) -> None:
    for item in extra:
        if item not in target:
            target.append(item)


def redact_object(
    obj: Any,
    *,
    include_pii: bool = False,
    _depth: int = 0,
) -> tuple[Any, list[str]]:
    """Recursively redact strings inside bounded JSON-like structures."""
    if _depth > 16:
        return obj, []
    if isinstance(obj, str):
        return redact_secrets(obj, include_pii=include_pii)
    if isinstance(obj, dict):
        out_dict: dict[Any, Any] = {}
        hits: list[str] = []
        for k, v in obj.items():
            red_v, sub_hits = redact_object(
                v, include_pii=include_pii, _depth=_depth + 1
            )
            out_dict[k] = red_v
            _merge_rule_hits(hits, sub_hits)
        return out_dict, hits
    if isinstance(obj, list):
        out_list: list[Any] = []
        hits = []
        for item in obj:
            red_item, sub_hits = redact_object(
                item, include_pii=include_pii, _depth=_depth + 1
            )
            out_list.append(red_item)
            _merge_rule_hits(hits, sub_hits)
        return out_list, hits
    return obj, []
