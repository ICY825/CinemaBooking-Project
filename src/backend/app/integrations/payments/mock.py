"""Cổng thanh toán giả cho dev/demo/test (PRD F5.4: VNPay sandbox / mock).

Kết quả gửi về `POST /api/v1/payments/mock/ipn` phải kèm chữ ký
`HMAC-SHA256(PAYMENT_MOCK_SECRET, "{txn_ref}|{transaction_id}|{amount}|{status}")` (hex), với
`amount` là số nguyên VND và `status` là `success` hoặc `failed`. Postman tự ký bằng CryptoJS
nên kiểm được cả luồng kiểm chữ ký.
"""

from __future__ import annotations

import hashlib
import hmac
from decimal import Decimal


def canonical(txn_ref: str, transaction_id: str, amount: Decimal | int, status: str) -> str:
    return f"{txn_ref}|{transaction_id}|{int(amount)}|{status}"


def sign(secret: str, txn_ref: str, transaction_id: str, amount: Decimal | int, status: str) -> str:
    message = canonical(txn_ref, transaction_id, amount, status).encode()
    return hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()


def verify(
    secret: str,
    signature: str,
    txn_ref: str,
    transaction_id: str,
    amount: Decimal | int,
    status: str,
) -> bool:
    expected = sign(secret, txn_ref, transaction_id, amount, status)
    return hmac.compare_digest(expected, signature.lower())


def payment_url(public_api_url: str, payment_id: int) -> str:
    """Trang "cổng" giả: gọi endpoint simulate (chỉ bật khi không phải production)."""
    return f"{public_api_url}/api/v1/payments/mock/{payment_id}/simulate?result=success"
