
"""
Team 2 - Student 1
CRC-32 and Convolutional Encoder

Configuration:
- CRC-32: standard zlib CRC-32
- Coding rate: 1/2
- Constraint length: 3
- Generator polynomials: (7, 5) octal
- Initial state: 00
- Bit order: MSB first
- Termination: two zero tail bits
"""

import zlib
from struct import pack


# --------------------------------------------------
# 1. CRC-32
# --------------------------------------------------

def append_crc(payload):
    """Append a 4-byte CRC-32 checksum to the payload."""
    if not isinstance(payload, bytes):
        raise TypeError("Payload must be bytes")

    checksum = zlib.crc32(payload) & 0xFFFFFFFF
    return payload + pack(">I", checksum)


def verify_crc(packet):
    """Verify the CRC-32 checksum of a packet."""
    if not isinstance(packet, bytes) or len(packet) < 4:
        return False

    payload = packet[:-4]
    received_crc = int.from_bytes(packet[-4:], byteorder="big")
    calculated_crc = zlib.crc32(payload) & 0xFFFFFFFF

    return received_crc == calculated_crc


# --------------------------------------------------
# 2. Convert bytes to bits
# --------------------------------------------------

def bytes_to_bits(data):
    """Convert bytes into bits, most significant bit first."""
    return [
        (byte >> shift) & 1
        for byte in data
        for shift in range(7, -1, -1)
    ]


# --------------------------------------------------
# 3. Rate-1/2 Convolutional Encoder
# --------------------------------------------------

def convolutional_encode(bits):
    """
    Encode bits using a rate-1/2 convolutional encoder.

    Constraint length: 3
    Generator polynomials: (7, 5) octal
    Initial state: 00
    Termination: two zero tail bits

    Output order: first generator, then second generator.
    """

    state1 = 0
    state2 = 0

    encoded = []

    # Add two zero tail bits to terminate the encoder.
    input_bits = list(bits) + [0, 0]

    for bit in input_bits:
        if bit not in (0, 1):
            raise ValueError("Input must contain only binary bits")

        # Generator 7 (111 octal)
        output1 = bit ^ state1 ^ state2

        # Generator 5 (101 octal)
        output2 = bit ^ state2

        encoded.extend([output1, output2])

        # Shift register update
        state2 = state1
        state1 = bit

    return encoded


# --------------------------------------------------
# 4. Packet Encoding
# --------------------------------------------------

def encode_packet(payload, coding_mode="uncoded"):
    """
    Append CRC-32 and encode the packet.

    coding_mode:
        'uncoded'       -> payload + CRC bytes
        'convolutional' -> rate-1/2 encoded bits
    """

    protected_data = append_crc(payload)

    if coding_mode == "uncoded":
        return protected_data

    elif coding_mode == "convolutional":
        bits = bytes_to_bits(protected_data)
        return convolutional_encode(bits)

    else:
        raise ValueError("Unknown coding mode")


# --------------------------------------------------
# 5. Demonstration
# --------------------------------------------------

if __name__ == "__main__":

    original_data = b"HELLO"

    print("Original payload:", original_data)

    protected = append_crc(original_data)

    print("\nCRC-32 protected data:", protected.hex())
    print("CRC verification:", verify_crc(protected))

    uncoded = encode_packet(original_data, "uncoded")

    print("\nUncoded output:")
    print(uncoded.hex())

    coded = encode_packet(original_data, "convolutional")

    print("\nOriginal bits:")
    print(bytes_to_bits(protected))

    print("\nConvolutionally encoded bits:")
    print(coded)

    print("\nOriginal bit count:", len(bytes_to_bits(protected)))
    print("Encoded bit count:", len(coded))
