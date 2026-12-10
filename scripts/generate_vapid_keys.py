"""Generate the VAPID key pair for web push (banner notifications).

    python scripts/generate_vapid_keys.py

Prints two lines to copy into the backend environment (never commit the private key):

    VAPID_PUBLIC_KEY=...
    VAPID_PRIVATE_KEY=...

The public key is safe to share: the app fetches it from GET /notifications/push/config. Generate the pair ONCE and keep it: replacing it
later makes every device that already turned notifications on stop receiving them until it subscribes again.
"""
from __future__ import annotations

import base64

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec


def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def main() -> None:
    key = ec.generate_private_key(ec.SECP256R1())
    private = b64url(key.private_numbers().private_value.to_bytes(32, "big"))
    public = b64url(key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint))
    print(f"VAPID_PUBLIC_KEY={public}")
    print(f"VAPID_PRIVATE_KEY={private}")


if __name__ == "__main__":
    main()
