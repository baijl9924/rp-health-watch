"""Pure-Python Ethereum Keccak-256, EIP-55 checksumming, and ABI encoding/decoding helpers.

Zero external dependencies. Implements original Keccak-256 padding (0x01),
not NIST SHA3-256 padding (0x06).
"""

from __future__ import annotations

import struct
from typing import Iterable, Tuple

_MASK64 = (1 << 64) - 1

_ROUND_CONSTANTS: Tuple[int, ...] = (
    0x0000000000000001, 0x0000000000008082, 0x800000000000808A, 0x8000000080008000,
    0x000000000000808B, 0x0000000080000001, 0x8000000080008081, 0x8000000000008009,
    0x000000000000008A, 0x0000000000000088, 0x0000000080008009, 0x000000008000000A,
    0x000000008000808B, 0x800000000000008B, 0x8000000000008089, 0x8000000000008003,
    0x8000000000008002, 0x8000000000000080, 0x000000000000800A, 0x800000008000000A,
    0x8000000080008081, 0x8000000000008080, 0x0000000080000001, 0x8000000080008008,
)

_ROT_OFFSETS: Tuple[Tuple[int, ...], ...] = (
    (0, 36, 3, 41, 18),
    (1, 44, 10, 45, 2),
    (62, 6, 43, 15, 61),
    (28, 55, 25, 21, 56),
    (27, 20, 39, 8, 14),
)


def _rotl64(value: int, shift: int) -> int:
    if shift == 0:
        return value
    return ((value << shift) | (value >> (64 - shift))) & _MASK64


def _keccak_f1600(state: list[list[int]]) -> list[list[int]]:
    for rc in _ROUND_CONSTANTS:
        c = [state[x][0] ^ state[x][1] ^ state[x][2] ^ state[x][3] ^ state[x][4] for x in range(5)]
        d = [c[(x - 1) % 5] ^ _rotl64(c[(x + 1) % 5], 1) for x in range(5)]
        for x in range(5):
            dx = d[x]
            for y in range(5):
                state[x][y] ^= dx

        b = [[0] * 5 for _ in range(5)]
        for x in range(5):
            for y in range(5):
                b[y][(2 * x + 3 * y) % 5] = _rotl64(state[x][y], _ROT_OFFSETS[x][y])

        for x in range(5):
            x1 = (x + 1) % 5
            x2 = (x + 2) % 5
            for y in range(5):
                state[x][y] = b[x][y] ^ ((~b[x1][y]) & b[x2][y])

        state[0][0] ^= rc
    return state


def keccak256(data: bytes) -> bytes:
    """Compute Ethereum Keccak-256 digest (32 bytes)."""
    rate = 136  # 1088 bits for Keccak-256
    padded = bytearray(data)
    padded.append(0x01)
    while len(padded) % rate != 0:
        padded.append(0x00)
    padded[-1] |= 0x80

    state = [[0] * 5 for _ in range(5)]
    for offset in range(0, len(padded), rate):
        block = padded[offset : offset + rate]
        for lane in range(17):
            x = lane % 5
            y = lane // 5
            state[x][y] ^= struct.unpack_from("<Q", block, lane * 8)[0]
        state = _keccak_f1600(state)

    out = bytearray()
    for lane in range(4):
        out += struct.pack("<Q", state[lane % 5][lane // 5])
    return bytes(out)


def selector(signature: str) -> str:
    """Return 4-byte hex function selector with '0x' prefix."""
    return "0x" + keccak256(signature.encode("utf-8"))[:4].hex()


def rocket_storage_contract_key(contract_name: str) -> bytes:
    """Compute RocketStorage key: keccak256(abi.encodePacked('contract.address', name))."""
    return keccak256(("contract.address" + contract_name).encode("utf-8"))


def normalize_address(addr: str) -> str:
    """Validate and return lowercase 0x-prefixed 20-byte Ethereum address."""
    if not isinstance(addr, str):
        raise ValueError(f"Address must be string, got {type(addr).__name__}")
    raw = addr.strip()
    if raw.startswith(("0x", "0X")):
        raw = raw[2:]
    if len(raw) != 40:
        raise ValueError(f"Invalid Ethereum address length: {addr!r}")
    try:
        int(raw, 16)
    except ValueError as exc:
        raise ValueError(f"Invalid hex in Ethereum address: {addr!r}") from exc
    return "0x" + raw.lower()


def to_checksum_address(addr: str) -> str:
    """Convert an Ethereum address to EIP-55 mixed-case checksum format."""
    low = normalize_address(addr)[2:]
    digest = keccak256(low.encode("ascii")).hex()
    chars = []
    for ch, h in zip(low, digest):
        if ch in "abcdef" and int(h, 16) >= 8:
            chars.append(ch.upper())
        else:
            chars.append(ch)
    return "0x" + "".join(chars)


def is_zero_address(addr: str) -> bool:
    return normalize_address(addr) == "0x" + "0" * 40


def encode_call(signature: str, *words: str) -> str:
    """Encode an ABI function call from signature and pre-encoded 32-byte hex words."""
    return selector(signature) + "".join(w.removeprefix("0x") for w in words)


def encode_bytes32(value: bytes) -> str:
    if len(value) != 32:
        raise ValueError(f"Expected 32 bytes, got {len(value)}")
    return value.hex()


def encode_address(addr: str) -> str:
    low = normalize_address(addr)[2:]
    return "0" * 24 + low


def encode_uint256(value: int) -> str:
    if value < 0 or value >= (1 << 256):
        raise ValueError(f"uint256 out of range: {value}")
    return f"{value:064x}"


def _clean_hex(data: str) -> str:
    if not isinstance(data, str) or not data.startswith("0x"):
        raise ValueError(f"Expected 0x-prefixed hex string, got {data!r}")
    raw = data[2:]
    if len(raw) % 64 != 0:
        raise ValueError(f"ABI return data length {len(raw)} is not a multiple of 64 hex chars")
    return raw


def decode_words(data: str, expected: int | None = None) -> list[str]:
    raw = _clean_hex(data)
    words = [raw[i : i + 64] for i in range(0, len(raw), 64)]
    if expected is not None and len(words) < expected:
        raise ValueError(f"Expected at least {expected} ABI words, got {len(words)}")
    return words


def decode_uint256(data: str) -> int:
    return int(decode_words(data, 1)[0], 16)


def decode_int256(data: str) -> int:
    val = decode_uint256(data)
    if val >= (1 << 255):
        val -= 1 << 256
    return val


def decode_bool(data: str) -> bool:
    return decode_uint256(data) != 0


def decode_address(data: str) -> str:
    word = decode_words(data, 1)[0]
    return to_checksum_address("0x" + word[24:])


def decode_queue_top(data: str) -> Tuple[str, bool, int]:
    w = decode_words(data, 3)
    return (
        to_checksum_address("0x" + w[0][24:]),
        int(w[1], 16) != 0,
        int(w[2], 16),
    )


def decode_uint256_tuple(data: str, count: int) -> Tuple[int, ...]:
    words = decode_words(data, count)
    return tuple(int(words[i], 16) for i in range(count))


def decode_address_array(data: str) -> list[str]:
    words = decode_words(data, 2)
    offset = int(words[0], 16) // 32
    if offset >= len(words):
        return []
    length = int(words[offset], 16)
    return [to_checksum_address("0x" + words[offset + 1 + i][24:]) for i in range(length)]


def decode_bytes32(data: str) -> str:
    return "0x" + decode_words(data, 1)[0]


def decode_uint256_array(data: str) -> list[int]:
    words = decode_words(data, 2)
    offset = int(words[0], 16) // 32
    if offset >= len(words):
        return []
    length = int(words[offset], 16)
    return [int(words[offset + 1 + i], 16) for i in range(length)]
