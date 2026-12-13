"""
Team 4 - Student 1: Wireless Paging and Session Control

Responsibilities:
- Send PAGE with a destination ID and session ID.
- Reply READY only for the matching user ID.
- Retry once on timeout, then stop.
- Reject stale READY replies so old sessions cannot start a media transfer.

Usage:
    python team4_student1.py test
    python team4_student1.py receiver --user-id 2
    python team4_student1.py sender --source-id 1 --dest-id 2 --pair-demo
"""

from __future__ import annotations

import argparse
import logging
import random
import socket
import struct
import threading
import time
from dataclasses import dataclass, field
from enum import IntEnum
from typing import Callable, Protocol

logger = logging.getLogger(__name__)

MAX_PAYLOAD_BYTES = 256
# Network-order 16-byte header stub (replaceable by Team 4 Student 2's parser):
# msg_type(1B), source_id(2B), dest_id(2B), session_id(4B),
# seq_num(2B), total_packets(2B), payload_length(2B), coding_mode(1B)
_HEADER_STRUCT = struct.Struct("!BHHIHHHB")


class MessageType(IntEnum):
    """Message types defined in Section 5 of the project brief."""

    PAGE = 1
    READY = 2
    IMAGE = 3
    AUDIO = 4
    END = 5


class CodingMode(IntEnum):
    """Channel coding modes defined in Section 5."""

    UNCODED = 0
    CONVOLUTIONAL_HALF = 1


@dataclass(frozen=True)
class PacketHeader:
    """Common 8-field packet header from Section 5."""

    msg_type: MessageType
    source_id: int
    destination_id: int
    session_id: int
    seq_num: int = 0
    total_packets: int = 1
    payload_length: int = 0
    coding_mode: CodingMode = CodingMode.CONVOLUTIONAL_HALF


@dataclass(frozen=True)
class Packet:
    """Protocol packet containing header and payload bytes."""

    header: PacketHeader
    payload: bytes = b""

    def __post_init__(self) -> None:
        if len(self.payload) > MAX_PAYLOAD_BYTES:
            raise ValueError(f"Payload exceeds {MAX_PAYLOAD_BYTES} bytes")
        if self.header.payload_length != len(self.payload):
            raise ValueError("Header payload_length does not match payload bytes")


def make_control_packet(
    msg_type: MessageType,
    source_id: int,
    destination_id: int,
    session_id: int,
    payload: bytes = b"",
) -> Packet:
    """Build a PAGE or READY packet with fixed rate-1/2 coding mode."""
    return Packet(
        header=PacketHeader(
            msg_type=msg_type,
            source_id=source_id,
            destination_id=destination_id,
            session_id=session_id,
            seq_num=0,
            total_packets=1,
            payload_length=len(payload),
            coding_mode=CodingMode.CONVOLUTIONAL_HALF,
        ),
        payload=payload,
    )


def pack_packet(packet: Packet) -> bytes:
    """Serialize a Packet into bytes (swap with Student 2's header builder later)."""
    h = packet.header
    return (
        _HEADER_STRUCT.pack(
            int(h.msg_type),
            h.source_id,
            h.destination_id,
            h.session_id,
            h.seq_num,
            h.total_packets,
            h.payload_length,
            int(h.coding_mode),
        )
        + packet.payload
    )


def unpack_packet(raw: bytes) -> Packet:
    """Deserialize bytes into a Packet (swap with Student 2's header parser later)."""
    if len(raw) < _HEADER_STRUCT.size:
        raise ValueError("Packet shorter than header size")

    (
        msg_type_val,
        source_id,
        destination_id,
        session_id,
        seq_num,
        total_packets,
        payload_length,
        coding_mode_val,
    ) = _HEADER_STRUCT.unpack_from(raw, 0)

    if payload_length > MAX_PAYLOAD_BYTES:
        raise ValueError(f"Invalid payload length: {payload_length}")

    payload = raw[_HEADER_STRUCT.size :]
    if len(payload) != payload_length:
        raise ValueError(f"Expected {payload_length} payload bytes, got {len(payload)}")

    return Packet(
        header=PacketHeader(
            msg_type=MessageType(msg_type_val),
            source_id=source_id,
            destination_id=destination_id,
            session_id=session_id,
            seq_num=seq_num,
            total_packets=total_packets,
            payload_length=payload_length,
            coding_mode=CodingMode(coding_mode_val),
        ),
        payload=payload,
    )


class PacketTransport(Protocol):
    """Byte-packet transport interface (UDP sockets or radio wrapper)."""

    def send(self, data: bytes) -> None: ...
    def recv(self, timeout_s: float) -> bytes | None: ...


class UDPSocketTransport:
    """UDP socket link for single-laptop loopback or two-laptop LAN testing."""

    def __init__(
        self,
        local_host: str,
        local_port: int,
        peer_host: str | None = None,
        peer_port: int | None = None,
        buffer_size: int = 4096,
    ) -> None:
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._sock.bind((local_host, local_port))
        self._fixed_peer = peer_host is not None and peer_port is not None
        self._peer_addr = (peer_host, peer_port) if self._fixed_peer else None
        self._buffer_size = buffer_size

    @property
    def local_address(self) -> tuple[str, int]:
        return self._sock.getsockname()

    def send(self, data: bytes) -> None:
        if self._peer_addr is None:
            raise RuntimeError("No peer address configured or learned yet")
        self._sock.sendto(data, self._peer_addr)

    def recv(self, timeout_s: float) -> bytes | None:
        self._sock.settimeout(max(0.0, timeout_s))
        try:
            data, addr = self._sock.recvfrom(self._buffer_size)
        except (socket.timeout, TimeoutError):
            return None
        if not self._fixed_peer:
            self._peer_addr = addr
        return data

    def close(self) -> None:
        self._sock.close()

    def __enter__(self) -> UDPSocketTransport:
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()


EncodeFn = Callable[[Packet], bytes]
DecodeFn = Callable[[bytes], Packet]


@dataclass(frozen=True)
class PagingResult:
    """Outcome of a PAGE handshake before starting media transfer."""

    success: bool
    session_id: int
    destination_id: int
    attempts: int
    reason: str
    ready_packet: Packet | None = None
    rejected_replies: tuple[Packet, ...] = field(default_factory=tuple)


class SenderPager:
    """Sends PAGE, retries once on timeout, and blocks stale READY replies."""

    def __init__(
        self,
        source_id: int,
        transport: PacketTransport,
        timeout_s: float = 2.0,
        max_retries: int = 1,
        encode_fn: EncodeFn = pack_packet,
        decode_fn: DecodeFn = unpack_packet,
    ) -> None:
        if max_retries < 0:
            raise ValueError("max_retries must be >= 0")
        if timeout_s <= 0:
            raise ValueError("timeout_s must be > 0")

        self.source_id = source_id
        self.transport = transport
        self.timeout_s = timeout_s
        self.max_retries = max_retries
        self._encode = encode_fn
        self._decode = decode_fn
        self._active_session_id: int | None = None
        self._confirmed_sessions: set[int] = set()

    @staticmethod
    def generate_session_id() -> int:
        return random.randint(1, 0xFFFFFFFF)

    def can_start_media(self, session_id: int) -> bool:
        """True only if session_id completed a valid PAGE -> READY handshake."""
        return session_id in self._confirmed_sessions

    def _is_valid_ready(
        self, packet: Packet, expected_dest_id: int, expected_session_id: int
    ) -> bool:
        h = packet.header
        return (
            h.msg_type == MessageType.READY
            and self._active_session_id == expected_session_id
            and h.session_id == expected_session_id
            and h.source_id == expected_dest_id
            and h.destination_id == self.source_id
        )

    def page(self, destination_id: int, session_id: int | None = None) -> PagingResult:
        """Send PAGE; retry once on timeout, then stop."""
        sid = session_id if session_id is not None else self.generate_session_id()
        total_attempts = 1 + self.max_retries
        rejected: list[Packet] = []

        self._active_session_id = sid
        try:
            for attempt in range(1, total_attempts + 1):
                pkt = make_control_packet(
                    msg_type=MessageType.PAGE,
                    source_id=self.source_id,
                    destination_id=destination_id,
                    session_id=sid,
                )
                logger.info(
                    "Attempt %d/%d: PAGE user %d (session=%d)",
                    attempt,
                    total_attempts,
                    destination_id,
                    sid,
                )
                self.transport.send(self._encode(pkt))

                deadline = time.monotonic() + self.timeout_s
                while True:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        break
                    raw = self.transport.recv(remaining)
                    if raw is None:
                        break

                    try:
                        reply = self._decode(raw)
                    except ValueError:
                        continue

                    if reply.header.msg_type != MessageType.READY:
                        continue

                    if self._is_valid_ready(reply, destination_id, sid):
                        self._confirmed_sessions.add(sid)
                        return PagingResult(
                            success=True,
                            session_id=sid,
                            destination_id=destination_id,
                            attempts=attempt,
                            reason="Valid READY received for current session",
                            ready_packet=reply,
                            rejected_replies=tuple(rejected),
                        )

                    rejected.append(reply)

            return PagingResult(
                success=False,
                session_id=sid,
                destination_id=destination_id,
                attempts=total_attempts,
                reason=f"Timed out after {self.max_retries} retry (no valid READY)",
                ready_packet=None,
                rejected_replies=tuple(rejected),
            )
        finally:
            self._active_session_id = None


class ReceiverPager:
    """Listens for PAGE and replies READY only for the matching user ID."""

    def __init__(
        self,
        user_id: int,
        transport: PacketTransport,
        encode_fn: EncodeFn = pack_packet,
        decode_fn: DecodeFn = unpack_packet,
    ) -> None:
        self.user_id = user_id
        self.transport = transport
        self._encode = encode_fn
        self._decode = decode_fn
        self.active_session_id: int | None = None

    def is_active_session(self, session_id: int) -> bool:
        """True only if session_id matches the accepted PAGE session."""
        return self.active_session_id is not None and self.active_session_id == session_id

    def handle_packet_bytes(self, raw: bytes) -> Packet | None:
        try:
            packet = self._decode(raw)
        except ValueError:
            return None

        h = packet.header
        if h.msg_type != MessageType.PAGE or h.destination_id != self.user_id:
            return None

        self.active_session_id = h.session_id
        ready = make_control_packet(
            msg_type=MessageType.READY,
            source_id=self.user_id,
            destination_id=h.source_id,
            session_id=h.session_id,
        )
        self.transport.send(self._encode(ready))
        return ready

    def listen_once(self, timeout_s: float = 0.5) -> Packet | None:
        raw = self.transport.recv(timeout_s)
        return None if raw is None else self.handle_packet_bytes(raw)

    def serve(self, stop_event: threading.Event, poll_s: float = 0.1) -> None:
        while not stop_event.is_set():
            self.listen_once(timeout_s=poll_s)


def run_pair_self_test() -> None:
    """Verify wrong ID, retry once, stale READY rejection, and valid READY over UDP."""
    with UDPSocketTransport("127.0.0.1", 0) as rx_sock:
        rx_host, rx_port = rx_sock.local_address
        receiver = ReceiverPager(user_id=2, transport=rx_sock)
        stop = threading.Event()
        thread = threading.Thread(target=receiver.serve, args=(stop, 0.02))
        thread.start()

        try:
            with UDPSocketTransport(
                "127.0.0.1", 0, peer_host=rx_host, peer_port=rx_port
            ) as tx_sock:
                sender = SenderPager(source_id=1, transport=tx_sock, timeout_s=0.1)

                # 1. Wrong user ID -> receiver ignores -> 1 retry -> stop
                wrong = sender.page(destination_id=99, session_id=1001)
                assert not wrong.success and wrong.attempts == 2
                assert not sender.can_start_media(1001)
                assert not receiver.is_active_session(1001)

                # 2. Stale READY injected to sender UDP port -> rejected
                tx_host, tx_port = tx_sock.local_address
                with UDPSocketTransport(
                    "127.0.0.1", 0, peer_host=tx_host, peer_port=tx_port
                ) as rogue:
                    stale = make_control_packet(MessageType.READY, 2, 1, 900)
                    rogue.send(pack_packet(stale))

                # 3. Correct user ID -> valid READY starts current session
                valid = sender.page(destination_id=2, session_id=1002)
                assert valid.success and valid.attempts == 1
                assert len(valid.rejected_replies) == 1
                assert valid.rejected_replies[0].header.session_id == 900
                assert sender.can_start_media(1002)
                assert receiver.is_active_session(1002)
        finally:
            stop.set()
            thread.join(timeout=1.0)

    print("PASS: wrong ID stops after 1 retry; stale READY rejected; valid READY opens session.")


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    parser = argparse.ArgumentParser(description="Team 4 - Student 1 Paging & Session Control")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("test", help="Run Pair Test checks over UDP loopback")

    rx = sub.add_parser("receiver", help="Run Laptop B receiver")
    rx.add_argument("--user-id", type=int, default=2)
    rx.add_argument("--host", default="127.0.0.1")
    rx.add_argument("--port", type=int, default=5002)

    tx = sub.add_parser("sender", help="Run Laptop A sender")
    tx.add_argument("--source-id", type=int, default=1)
    tx.add_argument("--dest-id", type=int, default=2)
    tx.add_argument("--peer-host", default="127.0.0.1")
    tx.add_argument("--peer-port", type=int, default=5002)
    tx.add_argument("--timeout", type=float, default=1.5)
    tx.add_argument("--pair-demo", action="store_true")

    args = parser.parse_args()
    if args.cmd == "test":
        run_pair_self_test()
    elif args.cmd == "receiver":
        stop = threading.Event()
        with UDPSocketTransport(args.host, args.port) as sock:
            pager = ReceiverPager(user_id=args.user_id, transport=sock)
            print(f"Receiver User {args.user_id:02d} listening on {args.host}:{args.port}")
            try:
                pager.serve(stop)
            except KeyboardInterrupt:
                stop.set()
    else:
        with UDPSocketTransport("0.0.0.0", 0, args.peer_host, args.peer_port) as sock:
            pager = SenderPager(source_id=args.source_id, transport=sock, timeout_s=args.timeout)
            targets = [(99, 1001), (args.dest_id, 1002)] if args.pair_demo else [(args.dest_id, None)]
            for dest_id, sid in targets:
                res = pager.page(destination_id=dest_id, session_id=sid)
                print(f"Dest={dest_id} | Success={res.success} | Session={res.session_id} | Attempts={res.attempts} | {res.reason}")


if __name__ == "__main__":
    main()
