import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

HOSTS = {
    "sandbox": (
        "https://openplatform.sandbox.test-stable.shopee.sg",
        "https://open.sandbox.test-stable.shopee.com/auth",
    ),
    "live": ("https://partner.shopeemobile.com", "https://open.shopee.com/auth"),
}


class ConfigError(Exception):
    pass


@dataclass
class Config:
    partner_id: int
    partner_key: str = field(repr=False)
    redirect_url: str
    api_host: str
    auth_url: str
    db_path: Path


def load(env_file=ROOT / ".env"):
    values = {}
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8-sig").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                values[key.strip()] = value.strip().strip("\"'")
    values.update({k: v for k, v in os.environ.items() if k.startswith("SHOPEE_")})

    env = values.get("SHOPEE_ENV", "sandbox")
    if env not in HOSTS:
        raise ConfigError("SHOPEE_ENV harus 'sandbox' atau 'live'.")
    for key in ("SHOPEE_PARTNER_ID", "SHOPEE_PARTNER_KEY", "SHOPEE_REDIRECT_URL"):
        if not values.get(key):
            raise ConfigError(f"{key} belum diisi. Salin .env.example menjadi .env lalu lengkapi.")
    if not values["SHOPEE_PARTNER_ID"].isdigit():
        raise ConfigError("SHOPEE_PARTNER_ID harus berupa angka.")

    api_host, auth_url = HOSTS[env]
    return Config(
        partner_id=int(values["SHOPEE_PARTNER_ID"]),
        partner_key=values["SHOPEE_PARTNER_KEY"],
        redirect_url=values["SHOPEE_REDIRECT_URL"],
        api_host=api_host,
        auth_url=auth_url,
        # Database terpisah supaya data uji tidak tercampur dengan data asli.
        db_path=ROOT / "data" / f"{env}.db",
    )
