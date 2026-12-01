"""Create a trusted HTTPS certificate for https://localhost (needed by Outlook add-ins) - no Node.js required.

    python -m scripts.make_dev_cert

Then trust it once (Windows, current user - a confirmation dialog appears):
    certutil -user -addstore Root "%USERPROFILE%\\.office-addin-dev-certs\\ca.crt"
"""
import datetime as dt
import ipaddress
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

out = Path.home() / ".office-addin-dev-certs"
out.mkdir(parents=True, exist_ok=True)
now = dt.datetime.now(dt.timezone.utc)

ca_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
ca_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "KASH Local Dev CA")])
ca = (x509.CertificateBuilder().subject_name(ca_name).issuer_name(ca_name).public_key(ca_key.public_key())
      .serial_number(x509.random_serial_number()).not_valid_before(now - dt.timedelta(days=1))
      .not_valid_after(now + dt.timedelta(days=365))
      .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
      .add_extension(x509.KeyUsage(False, False, False, False, False, True, True, False, False), critical=True)
      .sign(ca_key, hashes.SHA256()))

key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
cert = (x509.CertificateBuilder().subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "localhost")]))
        .issuer_name(ca_name).public_key(key.public_key()).serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(days=1)).not_valid_after(now + dt.timedelta(days=365))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName("localhost"),
                                                    x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]), critical=False)
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .sign(ca_key, hashes.SHA256()))

(out / "ca.crt").write_bytes(ca.public_bytes(serialization.Encoding.PEM))
(out / "localhost.crt").write_bytes(cert.public_bytes(serialization.Encoding.PEM))
(out / "localhost.key").write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL,
                                                       serialization.NoEncryption()))
print("Certificates written to", out)
print('Now trust the CA once:  certutil -user -addstore Root "%USERPROFILE%\\.office-addin-dev-certs\\ca.crt"')
print("(In Git Bash:  certutil -user -addstore Root \"$USERPROFILE/.office-addin-dev-certs/ca.crt\")")
