"""One POST on an already connected TLS socket. The peer never controls routing."""

import http.client
import socket
import ssl

from ._llm_protocol import RESPONSE_LIMIT
from ._provider_routes import HTTPSProfile


def connect(profile: HTTPSProfile) -> ssl.SSLSocket:
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    tls.minimum_version = ssl.TLSVersion.TLSv1_2
    # Explicit trust path in the immutable Linux image. Ignore host environment.
    tls.load_verify_locations(cafile="/etc/ssl/certs/ca-certificates.crt")
    channel = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    channel.settimeout(5)
    try:
        channel.connect((profile.address, 443))
        return tls.wrap_socket(channel, server_hostname=profile.tls_name)
    except BaseException:
        channel.close()
        raise


def post(channel: ssl.SSLSocket, profile: HTTPSProfile, payload: bytes) -> bytes:
    connection = http.client.HTTPConnection(profile.tls_name, timeout=5)
    connection.sock = channel
    # A failed or closed connection must never be reopened by http.client.
    connection.auto_open = False
    try:
        connection.request("POST", profile.path, body=payload, headers={
            "Host": profile.tls_name, "Content-Type": "application/json",
            "Accept": "application/json", "Connection": "close",
        })
        with connection.getresponse() as reply:
            if (
                reply.status != 200 or reply.getheader("Content-Type") != "application/json"
                or len(reply.headers.get_all("Content-Length", [])) != 1
                or reply.getheader("Content-Encoding") is not None
                or reply.getheader("Transfer-Encoding") is not None
                or reply.length is None or not 0 < reply.length <= RESPONSE_LIMIT
            ):
                raise ValueError("PROVIDER_RESPONSE_INVALID")
            length = reply.length
            response = reply.read(length)
            if len(response) != length:
                raise ValueError("PROVIDER_RESPONSE_INVALID")
            return response
    finally:
        connection.close()
