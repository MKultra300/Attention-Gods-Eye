"""An address of one's own with a real certificate, on this computer. It keeps what arrived."""
from __future__ import annotations

import datetime
import http.server
import json
import os
import ssl
import tempfile
import threading
from pathlib import Path


def serve(case, status=200, to=None) -> tuple[str, list]:
    """The address and the list of what it received. `status` may be a list: one answer after the other, the last one stays."""
    answers = list(status) if isinstance(status, (list, tuple)) else [status]
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    t = tempfile.TemporaryDirectory()
    case.addCleanup(t.cleanup)
    k, n = ec.generate_private_key(ec.SECP256R1()), x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "localhost")])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(n).issuer_name(n).public_key(k.public_key()).serial_number(1).not_valid_before(now - datetime.timedelta(days=1)).not_valid_after(now + datetime.timedelta(days=1))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName("localhost")]), False).add_extension(x509.BasicConstraints(ca=True, path_length=None), True).sign(k, hashes.SHA256()))
    f = Path(t.name) / "c.pem"
    f.write_bytes(k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()) + cert.public_bytes(serialization.Encoding.PEM))
    got = []

    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a): pass
        def do_POST(self):
            got.append((self.path, json.loads(self.rfile.read(int(self.headers["Content-Length"]))), dict(self.headers)))
            self.send_response(answers.pop(0) if len(answers) > 1 else answers[0])
            if to:
                self.send_header("Location", to)
            self.send_header("Content-Length", "0")
            self.end_headers()
    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(f)
    s.socket = ctx.wrap_socket(s.socket, server_side=True)
    threading.Thread(target=s.serve_forever, args=(0.05,), daemon=True).start()
    case.addCleanup(s.server_close)
    case.addCleanup(s.shutdown)
    old = os.environ.get("SSL_CERT_FILE")
    os.environ["SSL_CERT_FILE"] = str(f)
    case.addCleanup(lambda: os.environ.__setitem__("SSL_CERT_FILE", old) if old else os.environ.pop("SSL_CERT_FILE", None))
    return f"https://localhost:{s.server_address[1]}/hook", got
