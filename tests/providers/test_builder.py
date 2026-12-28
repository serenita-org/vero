import pytest
from yarl import URL

from providers.builder import Builder
from spec.utils import get_default_auth_data


@pytest.mark.parametrize(
    argnames=("builder_url", "expected_auth_data"),
    argvalues=[
        # Test cases defined in the builder-specs
        # https://github.com/ethereum/builder-specs/blob/main/specs/gloas/validator.md#default-auth-data
        pytest.param(
            URL("https://builder.example.com/"),
            b"builder.example.com",
        ),
        pytest.param(
            URL("HTTPS://Builder.Example.com:443/bids?x=1"),
            b"builder.example.com",
        ),
        pytest.param(
            URL("https://builder.example.com:8080"),
            b"builder.example.com",
        ),
        pytest.param(
            URL("https://user:pw@builder.example.com/"),
            b"builder.example.com",
        ),
        pytest.param(
            URL("https://10.0.0.5:18550/eth/v1/builder"),
            b"10.0.0.5",
        ),
        pytest.param(
            URL("https://[0:0:0:0:0:0:0:1]:8443/"),
            b"[::1]",
        ),
        pytest.param(
            URL("https://[::ffff:192.0.2.1]/"),
            b"[::ffff:c000:201]",
        ),
        # Additional regression cases beyond the upstream examples ensure that
        # IPv4-mapped IPv6 addresses consistently use hexadecimal groups across
        # Python versions, including equivalent input forms and boundary values.
        pytest.param(
            URL("https://[::ffff:c000:201]/"),
            b"[::ffff:c000:201]",
        ),
        pytest.param(
            URL("https://[::ffff:0.0.0.0]/"),
            b"[::ffff:0:0]",
        ),
        pytest.param(
            URL("https://[::ffff:0.0.0.1]/"),
            b"[::ffff:0:1]",
        ),
        pytest.param(
            URL("https://[::ffff:255.255.255.255]/"),
            b"[::ffff:ffff:ffff]",
        ),
    ],
)
async def test_get_default_auth_data(
    builder_url: URL, expected_auth_data: bytes
) -> None:
    assert get_default_auth_data(builder_url) == expected_auth_data


def test_missing_builder_request_auth() -> None:
    builder = Builder(builder_url="https://builder.example.com")
    with pytest.raises(KeyError, match="No builder request auth"):
        builder.get_signed_builder_request_auth(slot=123, proposer_pubkey="0x9abc")
