import hashlib
import hmac
import json
import time
import urllib.error
import urllib.request
from urllib.parse import parse_qs, urlencode, urlsplit

REFRESH_MARGIN = 300  # perbarui token 5 menit sebelum habis
MAX_ATTEMPTS = 4
RETRYABLE = {"error_rate_limit", "error_server", "error_inner", "error_network", "network"}


class ShopeeError(Exception):
    def __init__(self, code, message, request_id=""):
        self.code = code.removeprefix("common.")
        self.message = message
        suffix = f" (request_id: {request_id})" if request_id else ""
        super().__init__(f"{code}: {message}{suffix}")

    @property
    def is_invalid_token(self):
        # "invalid_acceess_token" memang ejaan dari Shopee.
        return self.code in ("invalid_acceess_token", "invalid_access_token") or (
            self.code == "error_auth" and "access_token" in self.message
        )


def make_sign(partner_key, partner_id, path, timestamp, access_token="", shop_id=""):
    base = f"{partner_id}{path}{timestamp}{access_token}{shop_id}"
    return hmac.new(partner_key.encode(), base.encode(), hashlib.sha256).hexdigest()


class Client:
    def __init__(self, config, store, sleep=time.sleep):
        self.config = config
        self.store = store
        self.sleep = sleep

    # --- Otorisasi ---

    def login_url(self):
        return self.config.auth_url + "?" + urlencode({
            "partner_id": self.config.partner_id,
            "auth_type": "seller",
            "redirect_uri": self.config.redirect_url,
            "response_type": "code",
        })

    def login(self, redirected_url):
        """Tukar URL hasil redirect Shopee menjadi token. Kode berlaku 10 menit, sekali pakai."""
        query = parse_qs(urlsplit(redirected_url.strip()).query)
        if "main_account_id" in query:
            raise ShopeeError("login", "Login memakai main account. Ulangi dengan akun toko langsung.")
        if "code" not in query or "shop_id" not in query:
            raise ShopeeError("login", "URL tidak berisi code dan shop_id. Tempel URL lengkap setelah redirect.")
        shop_id = int(query["shop_id"][0])
        data = self._send("POST", "/api/v2/auth/token/get", body={
            "code": query["code"][0], "shop_id": shop_id, "partner_id": self.config.partner_id,
        })
        self._save_token(shop_id, data)
        return shop_id

    def _save_token(self, shop_id, data):
        self.store.save_token(
            shop_id, data["access_token"], data["refresh_token"], int(time.time()) + data["expire_in"]
        )

    def _valid_token(self, rejected=None):
        """Token yang masih berlaku. `rejected` = access_token yang baru saja ditolak Shopee."""
        def usable(token):
            return token["access_token"] != rejected and token["expires_at"] - REFRESH_MARGIN > time.time()

        token = self.store.token()
        if token is None:
            raise ShopeeError("login", "Toko belum terhubung. Jalankan: python -m shopee login-url")
        if usable(token):
            return token
        # refresh_token hanya sekali pakai: kunci database supaya dua proses tidak
        # memakainya bersamaan, lalu cek lagi kalau-kalau proses lain sudah memperbarui.
        with self.store.transaction():
            token = self.store.token()
            if not usable(token):
                data = self._send("POST", "/api/v2/auth/access_token/get", body={
                    "refresh_token": token["refresh_token"],
                    "shop_id": token["shop_id"],
                    "partner_id": self.config.partner_id,
                })
                self._save_token(token["shop_id"], data)
        return self.store.token()

    def shop_id(self):
        return self._valid_token()["shop_id"]

    # --- Panggilan API ---

    def get(self, path, params):
        """GET ke Shop API, dengan refresh token dan percobaan ulang otomatis."""
        rejected = None
        attempt = 1
        while True:
            token = self._valid_token(rejected)
            try:
                return self._send("GET", path, params=params, token=token)
            except ShopeeError as error:
                if error.is_invalid_token and rejected is None:
                    rejected = token["access_token"]
                    continue
                if error.code not in RETRYABLE or attempt == MAX_ATTEMPTS:
                    raise
            self.sleep(2 ** attempt)
            attempt += 1

    def _send(self, method, path, params=None, body=None, token=None):
        timestamp = int(time.time())
        query = {"partner_id": self.config.partner_id, "timestamp": timestamp}
        if token:
            query["access_token"] = token["access_token"]
            query["shop_id"] = token["shop_id"]
        query["sign"] = make_sign(
            self.config.partner_key, self.config.partner_id, path, timestamp,
            query.get("access_token", ""), query.get("shop_id", ""),
        )
        request = urllib.request.Request(
            f"{self.config.api_host}{path}?{urlencode({**(params or {}), **query}, doseq=True)}",
            data=json.dumps(body).encode() if body is not None else None,
            headers={"Content-Type": "application/json"},
            method=method,
        )
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                raw = response.read()
        except urllib.error.HTTPError as error:
            raw = error.read()  # Shopee menaruh detail error di body JSON
            if not raw.lstrip().startswith(b"{"):
                code = "error_server" if error.code >= 500 else "http"
                raise ShopeeError(code, f"HTTP {error.code} dari {path}") from None
        except OSError as error:
            raise ShopeeError("network", f"Gagal menghubungi Shopee: {error}") from None
        try:
            data = json.loads(raw)
        except ValueError:
            raise ShopeeError("error_server", f"Respons {path} bukan JSON") from None
        if data.get("error"):
            raise ShopeeError(data["error"], data.get("message", ""), data.get("request_id", ""))
        return data
