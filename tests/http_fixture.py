import io
import socket


class FixtureSocket:
    def __init__(self, response: bytes):
        self.response = io.BytesIO(response)
        self.request = bytearray()
        self.closed = False

    def makefile(self, _mode):
        return self.response

    def sendall(self, data):
        self.request.extend(data)

    def close(self):
        self.closed = True


def resolved_ipv4(address: str, port: int = 80):
    return socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", (address, port)


def response_bytes(headers: dict[str, str], body: bytes = b"", status: str = "200 OK"):
    fields = "".join(f"{key}: {value}\r\n" for key, value in headers.items())
    return f"HTTP/1.1 {status}\r\n{fields}\r\n".encode("ascii") + body
