import ipaddress
import re

from yarl import URL


def encode_graffiti(graffiti_string: str) -> bytes:
    _graffiti_max_bytes = 32

    encoded = graffiti_string.encode("utf-8").ljust(_graffiti_max_bytes, b"\x00")
    if len(encoded) > _graffiti_max_bytes:
        raise ValueError(
            f"Encoded graffiti exceeds the maximum length of {_graffiti_max_bytes} bytes"
        )

    return encoded


def decode_graffiti(graffiti_bytes: bytes) -> str:
    return graffiti_bytes.rstrip(b"\x00").decode("utf-8")


def split_builder_url(url: str) -> tuple[str, str | None]:
    base_url, separator, auth_data = url.partition("#")
    if not separator:
        return base_url, None
    if re.fullmatch(r"0x(?:[0-9a-fA-F]{2}){1,4096}", auth_data) is None:
        raise ValueError(
            "Builder URL auth_data must be 0x-prefixed hex encoding 1 to 4096 bytes"
        )
    return base_url, auth_data.lower()


def get_default_auth_data(url: URL) -> bytes:
    host = url.host
    if host is None:
        raise ValueError(f"No host in URL: {url}")

    if ":" in host:  # IPv6 literal
        address = ipaddress.IPv6Address(host)
        mapped = address.ipv4_mapped
        if mapped is not None:
            # Auth data requires hex groups; newer Python versions use mixed notation.
            value = int(mapped)
            host = f"::ffff:{value >> 16:x}:{value & 0xFFFF:x}"
        else:
            host = address.compressed
        host = f"[{host}]"

    return host.encode("ascii")
