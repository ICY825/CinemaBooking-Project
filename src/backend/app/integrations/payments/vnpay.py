"""VNPay sandbox, API thanh toán phiên bản 2.1.0.

- URL thanh toán: các tham số `vnp_*` sắp theo tên, nối dạng query (urlencode, dấu cách thành
  `+`), ký `HMAC-SHA512(vnp_HashSecret, query)` rồi thêm `vnp_SecureHash`.
- IPN / Return URL: bỏ `vnp_SecureHash`, `vnp_SecureHashType`, dựng lại chuỗi y hệt và so chữ ký.
- `vnp_Amount` = số tiền VND x 100. Thời gian theo GMT+7, dạng `yyyyMMddHHmmss`.
- Thanh toán thành công khi `vnp_ResponseCode == "00"` và `vnp_TransactionStatus == "00"`.
- IPN trả JSON `{"RspCode", "Message"}`: 00 xác nhận, 01 không có đơn, 02 đã xác nhận trước đó,
  04 sai số tiền, 97 sai chữ ký, 99 lỗi khác.
"""

from __future__ import annotations

import hashlib
import hmac
from collections.abc import Mapping
from datetime import datetime, timedelta
from decimal import Decimal
from urllib.parse import quote_plus, urlencode

from app.core.constants import LOCAL_TZ


VERSION = "2.1.0"
_HASH_FIELDS_EXCLUDED = {"vnp_SecureHash", "vnp_SecureHashType"}


def _query(params: Mapping[str, str]) -> str:
    return urlencode(sorted(params.items()), quote_via=quote_plus)


def _sign(secret: str, params: Mapping[str, str]) -> str:
    return hmac.new(secret.encode(), _query(params).encode(), hashlib.sha512).hexdigest()


def _vn_time(moment: datetime) -> str:
    return moment.astimezone(LOCAL_TZ).strftime("%Y%m%d%H%M%S")


def payment_url(
    *,
    pay_url: str,
    tmn_code: str,
    hash_secret: str,
    txn_ref: str,
    amount: Decimal,
    order_info: str,
    return_url: str,
    client_ip: str,
    created_at: datetime,
    expires_in: timedelta,
) -> str:
    params = {
        "vnp_Version": VERSION,
        "vnp_Command": "pay",
        "vnp_TmnCode": tmn_code,
        "vnp_Amount": str(int(amount * 100)),
        "vnp_CurrCode": "VND",
        "vnp_TxnRef": txn_ref,
        "vnp_OrderInfo": order_info,
        "vnp_OrderType": "other",
        "vnp_Locale": "vn",
        "vnp_ReturnUrl": return_url,
        "vnp_IpAddr": client_ip,
        "vnp_CreateDate": _vn_time(created_at),
        "vnp_ExpireDate": _vn_time(created_at + expires_in),
    }
    return f"{pay_url}?{_query(params)}&vnp_SecureHash={_sign(hash_secret, params)}"


def verify(hash_secret: str, params: Mapping[str, str]) -> bool:
    signature = params.get("vnp_SecureHash", "")
    data = {
        k: v for k, v in params.items() if k.startswith("vnp_") and k not in _HASH_FIELDS_EXCLUDED
    }
    return bool(signature) and hmac.compare_digest(_sign(hash_secret, data), signature.lower())


def sign_params(hash_secret: str, params: Mapping[str, str]) -> dict[str, str]:
    """Thêm `vnp_SecureHash` vào bộ tham số (dùng cho test, mô phỏng VNPay gọi IPN)."""
    return {**params, "vnp_SecureHash": _sign(hash_secret, params)}


def amount_of(params: Mapping[str, str]) -> Decimal:
    return Decimal(params.get("vnp_Amount", "0")) / 100


def is_success(params: Mapping[str, str]) -> bool:
    return params.get("vnp_ResponseCode") == "00" and params.get("vnp_TransactionStatus") == "00"
