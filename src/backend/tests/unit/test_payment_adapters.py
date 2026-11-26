"""Adapter cổng thanh toán: ký và kiểm chữ ký (task 5.1)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from urllib.parse import parse_qsl, urlsplit

from app.integrations.payments import mock, vnpay


SECRET = "secret-for-test"


def test_mock_signature_roundtrip_and_tamper_detection():
    sig = mock.sign(SECRET, "ref1", "TX1", Decimal("150000.00"), "success")
    assert mock.verify(SECRET, sig, "ref1", "TX1", 150000, "success")
    assert mock.verify(SECRET, sig.upper(), "ref1", "TX1", 150000, "success")
    assert not mock.verify(SECRET, sig, "ref1", "TX1", 150001, "success")
    assert not mock.verify(SECRET, sig, "ref1", "TX1", 150000, "failed")
    assert not mock.verify("other", sig, "ref1", "TX1", 150000, "success")


def test_vnpay_payment_url_is_signed_and_uses_vnpay_conventions():
    created = datetime(2026, 11, 27, 3, 0, tzinfo=UTC)  # 10:00 giờ Việt Nam
    url = vnpay.payment_url(
        pay_url="https://sandbox.vnpayment.vn/paymentv2/vpcpay.html",
        tmn_code="TMN01",
        hash_secret=SECRET,
        txn_ref="abc123",
        amount=Decimal("253000.00"),
        order_info="Thanh toan don ve 7",
        return_url="http://localhost:8000/api/v1/payments/vnpay/return",
        client_ip="127.0.0.1",
        created_at=created,
        expires_in=timedelta(minutes=10),
    )
    parts = urlsplit(url)
    assert parts.netloc == "sandbox.vnpayment.vn"
    params = dict(parse_qsl(parts.query))
    assert params["vnp_Amount"] == "25300000"  # x 100
    assert (params["vnp_CreateDate"], params["vnp_ExpireDate"]) == (
        "20261127100000",
        "20261127101000",
    )
    assert params["vnp_OrderInfo"] == "Thanh toan don ve 7"
    assert "+" in parts.query  # dấu cách mã hoá thành + như VNPay yêu cầu
    assert vnpay.verify(SECRET, params)
    assert not vnpay.verify(SECRET, {**params, "vnp_Amount": "1"})
    assert not vnpay.verify("other", params)


def test_vnpay_ipn_helpers():
    params = vnpay.sign_params(
        SECRET,
        {
            "vnp_TxnRef": "abc",
            "vnp_Amount": "7500000",
            "vnp_ResponseCode": "00",
            "vnp_TransactionStatus": "00",
        },
    )
    assert vnpay.verify(SECRET, {**params, "vnp_SecureHashType": "HmacSHA512"})
    assert vnpay.amount_of(params) == Decimal(75000)
    assert vnpay.is_success(params)
    assert not vnpay.is_success({**params, "vnp_ResponseCode": "24"})  # khách huỷ
    assert not vnpay.verify(SECRET, {k: v for k, v in params.items() if k != "vnp_SecureHash"})
