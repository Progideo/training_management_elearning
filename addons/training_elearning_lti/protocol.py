"""Strict Resource Link profile. No framework state, I/O to tools or error redirects."""
import hashlib
import json
import os
import re
import secrets
import stat
from types import SimpleNamespace
from urllib.parse import urlsplit

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from lti1p3platform.message_launch import MessageLaunchAbstract
from lti1p3platform.oidc_login import OIDCLoginAbstract
from lti1p3platform.registration import Registration

KEY_DIR = "/run/secrets/lti"
LEARNER = "http://purl.imsglobal.org/vocab/lis/v2/membership#Learner"
FIXED = {"scope": "openid", "response_type": "id_token", "response_mode": "form_post", "prompt": "none"}
LABEL = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"


class Refused(ValueError):
    """Never include a callback argument or key material in an exception."""


def require(ok):
    if not ok:
        raise Refused()


def identifier(value):
    require(isinstance(value, str) and re.fullmatch(r"[a-zA-Z0-9._:~-]{1,255}", value))
    return value


def endpoint(value, *, origin=False):
    # Pilot: standard HTTPS port, literal DNS name and canonical paths only.
    require(isinstance(value, str) and len(value) <= 2048)
    require(re.fullmatch(r"https://[a-z0-9.-]+(?:/[a-zA-Z0-9._~-]+)*/?", value))
    parsed = urlsplit(value)
    host = parsed.netloc
    require(len(host) <= 253 and re.fullmatch(rf"(?:{LABEL}\.)+[a-z]{{2,63}}", host))
    require(host.split(".")[-1] not in {"localhost", "internal", "local", "lan", "home", "onion"})
    require(not set(parsed.path.split("/")).intersection({".", ".."}))
    require(not origin or not parsed.path)
    return host


def urls(login, target, redirects):
    host = endpoint(login)
    require(1 <= len(redirects) <= 16 and len(set(redirects)) == len(redirects))
    require(all(endpoint(url) == host for url in [target, *redirects]))


def digest(*parts):
    require(all(isinstance(x, str) and 0 < len(x) <= 4096 for x in parts))
    return hashlib.sha256(json.dumps(parts, separators=(",", ":")).encode()).hexdigest()


def key_material(slot):
    require(isinstance(slot, str) and re.fullmatch("[0-9a-f]{32}", slot))
    try:
        fd = os.open(os.path.join(KEY_DIR, slot + ".pem"), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as handle:
            info = os.fstat(handle.fileno())
            require(stat.S_ISREG(info.st_mode) and info.st_uid == os.geteuid())
            require(stat.S_IMODE(info.st_mode) in (0o400, 0o600) and info.st_size <= 16384)
            pem = handle.read(16385)
        key = serialization.load_pem_private_key(pem, password=None)
        require(isinstance(key, rsa.RSAPrivateKey) and key.key_size >= 2048)
        pub = key.public_key().public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
        ).decode("ascii")
        jwk = Registration.get_jwk(pub)
        require(jwk.get("kid") and set(jwk) == {"kid", "kty", "alg", "use", "n", "e"})
        return pem.decode("ascii"), jwk
    except Exception:
        raise Refused() from None


def public_keys(keys):
    return {"keys": [{k: record["public"][k] for k in ("kid", "kty", "alg", "use", "n", "e")}
                     for record in keys if record.get("public")]}


def validate(pairs, reg, login_hint, message_hint):
    # Caller supplies all raw pairs, never a flattened request.params dictionary.
    expected = dict(FIXED, client_id=reg.get_client_id(), login_hint=login_hint,
                    lti_message_hint=message_hint)
    data = {}
    for name, value in pairs:
        require(name in expected or name in ("nonce", "state", "redirect_uri"))
        require(name not in data and isinstance(value, str) and re.fullmatch(r"[!-~]{1,2048}", value))
        data[name] = value
    require(set(data) == set(expected) | {"nonce", "state", "redirect_uri"})
    require(all(isinstance(v, str) and v.isascii() and secrets.compare_digest(data[k], v)
                for k, v in expected.items()))
    require(data["redirect_uri"] in reg.get_tool_redirect_uris())
    return data


class _Login(OIDCLoginAbstract):
    def set_lti_message_hint(self, **kwargs):
        self._lti_message_hint = kwargs["hint"]

    def get_redirect(self, url):
        return url

    def render_error_page(self, *args, **kwargs):
        raise Refused()


class _Launch(MessageLaunchAbstract):
    def render_launch_form(self, launch_data, **kwargs):
        return launch_data

    def get_error_response(self, *args, **kwargs):
        raise Refused() from None

    get_redirect = render_error_page = get_error_response


class Adapter:
    """One instance per operation. Only trusted, immutable configuration enters here."""

    def __init__(self, issuer, client, deployment, login, target, redirects):
        endpoint(issuer, origin=True)
        urls(login, target, redirects)
        self._reg = (Registration().set_iss(issuer).set_client_id(identifier(client))
                     .set_deployment_id(identifier(deployment)).set_oidc_login_url(login)
                     .set_launch_url(target).set_tool_redirect_uris(list(redirects)))

    def get_registration(self):
        return self._reg

    def initiate(self, login_hint, message_hint):
        login = _Login(None, self)
        login.set_lti_message_hint(hint=identifier(message_hint))
        return login.prepare_preflight_url(identifier(login_hint))

    def authorize(self, pairs, login_hint, message_hint, *, consume, signing_key):
        # consume() must atomically check the session, grant, revision, ticket and nonce.
        data = validate(pairs, self._reg, login_hint, message_hint)
        subject, link = consume(data["nonce"])
        pem, public = signing_key()
        self._reg.set_platform_private_key(pem)
        try:
            require(self._reg.get_kid() == public["kid"])
            launch = _Launch(SimpleNamespace(get_data=data), self)
            launch.set_user_data(identifier(subject), [LEARNER])
            launch.set_resource_link_claim(identifier(link))
            launch.set_id_token_expiration(90)
            form = launch.lti_launch()
            require(form["launch_url"] == data["redirect_uri"] and form["state"] == data["state"])
            return form
        except Exception:
            raise Refused() from None
        finally:
            self._reg.set_platform_private_key("")
