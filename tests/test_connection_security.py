"""A server on another computer must prove who it is before it learns anything.

The fake server speaks just enough of the MySQL protocol to record what a client
sends. It passes for a remote server under a name that resolves to this computer.
"""

from __future__ import annotations

import re
import socket
import ssl
import struct
import threading
import time
import tomllib
from collections.abc import Callable
from contextlib import suppress
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from packaging.requirements import Requirement
from pymysql.constants import CLIENT
from sqlalchemy.exc import OperationalError

from helpers import REMOTE, resolve_remote_to_this_computer
from olist_analytics import db as database
from olist_analytics.config import ConfigError, DatabaseSettings, Settings, load_settings
from olist_analytics.db import make_engine

PASSWORD = "synthetic-password-for-tests"
# The fake server refuses every login, so a client that got that far sees this.
REFUSED = "1045"


class Authority:
    """A throwaway certificate authority."""

    def __init__(self, folder: Path, name: str) -> None:
        self.folder = folder
        self.name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])
        self.key = ec.generate_private_key(ec.SECP256R1())
        usage = x509.KeyUsage(False, False, False, False, False, True, True, False, False)
        certificate = (
            self._builder(self.name, self.key.public_key(), timedelta(days=1))
            .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
            .add_extension(usage, critical=True)
            .sign(self.key, hashes.SHA256())
        )
        self.file = folder / f"{name}.pem"
        self.file.write_bytes(certificate.public_bytes(serialization.Encoding.PEM))

    def _builder(
        self, subject: x509.Name, key: ec.EllipticCurvePublicKey, lifetime: timedelta
    ) -> x509.CertificateBuilder:
        issuer_key = self.key.public_key()
        return (
            x509.CertificateBuilder()
            .subject_name(subject)
            .issuer_name(self.name)
            .public_key(key)
            .serial_number(x509.random_serial_number())
            .not_valid_before(datetime.now(UTC) - timedelta(days=2))
            .not_valid_after(datetime.now(UTC) + lifetime)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(key), critical=False)
            .add_extension(
                x509.AuthorityKeyIdentifier.from_issuer_public_key(issuer_key), critical=False
            )
        )

    def certify(self, host: str, lifetime: timedelta = timedelta(days=1)) -> Path:
        """A server certificate for ``host`` and its key, in one PEM file."""
        key = ec.generate_private_key(ec.SECP256R1())
        subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, host)])
        certificate = (
            self._builder(subject, key.public_key(), lifetime)
            .add_extension(x509.SubjectAlternativeName([x509.DNSName(host)]), critical=False)
            .sign(self.key, hashes.SHA256())
        )
        path = self.folder / f"{host}.{certificate.serial_number}.pem"
        path.write_bytes(
            certificate.public_bytes(serialization.Encoding.PEM)
            + key.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption(),
            )
        )
        return path


class FakeServer:
    """Accepts one connection, asks for the password and then refuses the login.

    It answers the login after ``pause`` seconds, or never if that is None. With
    ``greets=False`` it accepts the connection and never says anything.
    """

    def __init__(
        self, certificate: Path | None = None, *, greets: bool = True, pause: float | None = 0
    ) -> None:
        self.received = b""  # all that the client sent, except its request for TLS
        self._greets = greets
        self._pause = pause
        self._tls: ssl.SSLContext | None = None
        if certificate is not None:
            self._tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            self._tls.load_cert_chain(certificate)
        self._listener = socket.create_server(("127.0.0.1", 0))
        self.port: int = self._listener.getsockname()[1]
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    def _greeting(self) -> bytes:
        offered = CLIENT.PROTOCOL_41 | CLIENT.SECURE_CONNECTION | CLIENT.PLUGIN_AUTH
        if self._tls is not None:
            offered |= CLIENT.SSL
        return (
            b"\x0a8.4.0\0"
            + struct.pack("<I8sx", 1, b"saltsalt")
            + struct.pack("<HBHHB10x", offered & 0xFFFF, 255, 2, offered >> 16, 21)
            + b"saltsaltsalt\0caching_sha2_password\0"
        )

    def _serve(self) -> None:
        connection, _ = self._listener.accept()
        connection.settimeout(10)  # so a client without a limit fails instead of hanging
        with suppress(OSError):  # the client may leave at any point
            if self._greets:
                _send(connection, 0, self._greeting())
            packet = _receive(connection)
            if self._tls is not None and len(packet) == 32:  # a request for TLS, nothing else
                connection = self._tls.wrap_socket(connection, server_side=True)
                packet = _receive(connection)
            self.received += packet
            if self._tls is not None:
                _send(connection, 3, b"\x01\x04")  # "send the password itself"
                self.received += _receive(connection)
            if self._pause is None:
                _receive(connection)  # returns when the client gives up
            else:
                time.sleep(self._pause)
            answer = b"\xff" + struct.pack("<H", 1045) + b"#28000Access denied by the fake server"
            _send(connection, 2 if self._tls is None else 5, answer)
        connection.close()

    def wait(self) -> None:
        """Wait until the connection is over, so ``received`` is complete."""
        self._thread.join(timeout=20)
        assert not self._thread.is_alive()
        self._listener.close()


def _send(connection: socket.socket, number: int, payload: bytes) -> None:
    connection.sendall(struct.pack("<I", len(payload))[:3] + bytes([number]) + payload)


def _receive(connection: socket.socket) -> bytes:
    """The next packet, or nothing if the client has closed the connection."""
    with connection.makefile("rb", buffering=0) as stream:
        header = stream.read(4)
        if header is None or len(header) < 4:
            return b""
        return stream.read(int.from_bytes(header[:3], "little")) or b""


@pytest.fixture(scope="module")
def trusted(tmp_path_factory: pytest.TempPathFactory) -> Authority:
    return Authority(tmp_path_factory.mktemp("trusted"), "trusted")


@pytest.fixture(scope="module")
def stranger(tmp_path_factory: pytest.TempPathFactory) -> Authority:
    return Authority(tmp_path_factory.mktemp("stranger"), "stranger")


@pytest.fixture(autouse=True)
def system(monkeypatch: pytest.MonkeyPatch, trusted: Authority) -> None:
    """The system trusts ``trusted``, and ``REMOTE`` resolves to this computer."""
    monkeypatch.setenv("SSL_CERT_FILE", str(trusted.file))
    resolve_remote_to_this_computer(monkeypatch)


def _settings(host: str, port: int = 3306, ssl_ca: Path | None = None, **more: str) -> Settings:
    environ = {
        "OLIST_DB_HOST": host,
        "OLIST_DB_PORT": str(port),
        "OLIST_DB_PASSWORD": PASSWORD,
        "OLIST_DB_SSL_CA": str(ssl_ca or ""),
        **more,
    }
    return load_settings(env_file=Path("missing.env"), environ=environ)


def _login_error(settings: Settings) -> str:
    """Why the attempt to log in failed; no attempt succeeds here."""
    engine = make_engine(settings)
    with pytest.raises(OperationalError) as info, engine.connect():
        pass
    engine.dispose()
    return str(info.value.orig)


# ------------------------------------------------------------- certificate check
@pytest.mark.parametrize("own_file", [False, True], ids=["system store", "OLIST_DB_SSL_CA"])
def test_a_server_with_a_valid_certificate_gets_the_login(
    trusted: Authority, own_file: bool
) -> None:
    """Also proves that the fake server records a password that reaches it."""
    server = FakeServer(trusted.certify(REMOTE))
    error = _login_error(_settings(REMOTE, server.port, trusted.file if own_file else None))
    server.wait()
    assert REFUSED in error
    assert b"olist_app" in server.received
    assert PASSWORD.encode() in server.received


Case = Callable[[Authority, Authority], tuple[Path | None, Path | None]]
UNSAFE: dict[str, tuple[Case, str]] = {
    # What the server presents, OLIST_DB_SSL_CA, and why the connection ends.
    "no encryption": (lambda trusted, stranger: (None, None), "SSL is required"),
    "no encryption, own file": (lambda trusted, _: (None, trusted.file), "SSL is required"),
    "unknown authority": (
        lambda trusted, stranger: (stranger.certify(REMOTE), None),
        "unable to get local issuer certificate",
    ),
    "authority missing in the own file": (
        lambda trusted, stranger: (trusted.certify(REMOTE), stranger.file),
        "unable to get local issuer certificate",
    ),
    "other name": (lambda trusted, _: (trusted.certify("other.test"), None), "ostname mismatch"),
    "other name, own file": (
        lambda trusted, _: (trusted.certify("other.test"), trusted.file),
        "ostname mismatch",
    ),
    "expired": (
        lambda trusted, _: (trusted.certify(REMOTE, timedelta(hours=-1)), None),
        "certificate has expired",
    ),
}


@pytest.mark.parametrize(("case", "reason"), UNSAFE.values(), ids=UNSAFE)
def test_an_unsafe_remote_server_learns_nothing(
    trusted: Authority, stranger: Authority, case: Case, reason: str
) -> None:
    certificate, ssl_ca = case(trusted, stranger)
    server = FakeServer(certificate)
    error = _login_error(_settings(REMOTE, server.port, ssl_ca))
    server.wait()
    assert reason in error
    assert server.received == b""  # neither the password nor the user name


@pytest.mark.parametrize("env", ["local", "cloud", "ci"])
def test_no_setting_turns_the_check_off(env: str) -> None:
    context = _settings(REMOTE, OLIST_ENV=env).db.tls_context()
    assert context is not None
    assert context.verify_mode is ssl.CERT_REQUIRED
    assert context.check_hostname
    assert context.minimum_version is ssl.TLSVersion.TLSv1_2


@pytest.mark.parametrize("content", [None, "", "not a certificate"])
def test_an_unusable_authority_file_is_an_error(tmp_path: Path, content: str | None) -> None:
    file = tmp_path / "ca.pem"
    if content is not None:
        file.write_text(content, encoding="utf-8")
    with pytest.raises(ConfigError, match=r"OLIST_DB_SSL_CA=.*not a readable PEM"):
        make_engine(_settings(REMOTE, ssl_ca=file))


@pytest.mark.parametrize(
    ("host", "remote"),
    [
        ("localhost", False),
        ("LocalHost", False),
        ("127.0.0.1", False),
        ("127.8.9.10", False),
        ("::1", False),
        ("gateway01.eu-central-1.prod.aws.tidbcloud.com", True),
        ("192.168.1.20", True),
        ("10.0.0.5", True),
        ("0.0.0.0", True),  # noqa: S104 - an address to classify, nothing listens on it
        ("2001:db8::1", True),
        ("mysql", True),
        ("localhost.example.com", True),
        ("127.0.0.1.example.com", True),
        ("127.1", True),  # also this computer, but in doubt the stricter rule applies
    ],
)
def test_only_this_computer_is_not_remote(host: str, remote: bool) -> None:
    db = DatabaseSettings(host=host, port=3306, user="u", password=PASSWORD)
    assert db.is_remote is remote
    assert (db.tls_context() is not None) is remote


@pytest.mark.parametrize("host", ["localhost", "127.0.0.1"])
@pytest.mark.parametrize("encrypted", [False, True])
def test_a_server_on_this_computer_needs_no_certificate(
    stranger: Authority, host: str, encrypted: bool
) -> None:
    server = FakeServer(stranger.certify("mysql") if encrypted else None)
    assert REFUSED in _login_error(_settings(host, server.port))
    server.wait()
    assert b"olist_app" in server.received


def test_a_configured_authority_is_also_checked_on_this_computer(
    trusted: Authority, stranger: Authority
) -> None:
    server = FakeServer(stranger.certify("localhost"))
    error = _login_error(_settings("localhost", server.port, trusted.file))
    server.wait()
    assert "certificate verify failed" in error
    assert server.received == b""


def test_every_connection_goes_through_make_engine(project_root: Path) -> None:
    connects = re.compile(r"\bcreate_engine\(|\bpymysql\.connect\(|\bimport connect\b")
    files = [*(project_root / "src").rglob("*.py"), *(project_root / "scripts").rglob("*.py")]
    found = {path.name for path in files if connects.search(path.read_text(encoding="utf-8"))}
    # The second one prepares CI's throwaway servers and refuses any other computer.
    assert found == {"db.py", "provision_database.py"}


def test_drivers_that_give_up_the_check_are_refused(project_root: Path) -> None:
    """Before 1.2, PyMySQL sent the login unencrypted if the server offered no TLS."""
    project = tomllib.loads((project_root / "pyproject.toml").read_text(encoding="utf-8"))
    dependencies = [Requirement(line) for line in project["project"]["dependencies"]]
    driver = next(r for r in dependencies if r.name == "PyMySQL")
    assert "1.1.3" not in driver.specifier
    assert "1.2.4" in driver.specifier


# ------------------------------------------------------------------- time limits
def test_a_remote_server_that_says_nothing_is_given_up(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(database, "ANSWER_LIMIT", 0.3)
    server = FakeServer(greets=False)
    assert "timed out" in _login_error(_settings(REMOTE, server.port))
    server.wait()


def test_a_remote_server_that_stops_answering_is_given_up(
    monkeypatch: pytest.MonkeyPatch, trusted: Authority
) -> None:
    monkeypatch.setattr(database, "ANSWER_LIMIT", 2)
    server = FakeServer(trusted.certify(REMOTE), pause=None)
    assert "timed out" in _login_error(_settings(REMOTE, server.port))
    server.wait()
    assert PASSWORD.encode() in server.received  # silent only after the login


def test_a_server_on_this_computer_may_take_its_time(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(database, "ANSWER_LIMIT", 0.1)
    server = FakeServer(pause=0.5)
    assert REFUSED in _login_error(_settings("127.0.0.1", server.port))
    server.wait()


def test_an_unreachable_server_is_given_up(monkeypatch: pytest.MonkeyPatch) -> None:
    limits: list[float] = []

    def unreachable(address: tuple[str, int], timeout: float) -> socket.socket:
        limits.append(timeout)
        raise TimeoutError("timed out")

    monkeypatch.setattr(socket, "create_connection", unreachable)
    assert "timed out" in _login_error(_settings(REMOTE))
    assert limits == [database.CONNECT_LIMIT]


def test_limits_fit_tidb_cloud() -> None:
    """It drops connections after 340 silent seconds, without telling the client."""
    assert 0 < database.CONNECT_LIMIT <= 30
    assert 60 <= database.ANSWER_LIMIT < 340
    assert 0 < database.CONNECTION_AGE_LIMIT < 340
