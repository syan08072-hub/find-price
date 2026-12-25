import hashlib

from find_price.taobao_client import TaobaoClient


def reference_sign(params: dict, secret: str) -> str:
    filtered = {k: v for k, v in params.items() if k != "sign" and v is not None and v != ""}
    raw = secret + "".join(f"{k}{filtered[k]}" for k in sorted(filtered)) + secret
    return hashlib.md5(raw.encode("utf-8")).hexdigest().upper()


def test_sign_matches_reference():
    client = TaobaoClient("appkey", "secret")
    params = {
        "method": "taobao.tbk.dg.material.optional",
        "app_key": "appkey",
        "timestamp": "2026-11-16 12:00:00",
        "format": "json",
        "v": "2.0",
        "sign_method": "md5",
        "q": "iPhone 16",
        "adzone_id": "116339750211",
    }
    assert client.sign(params) == reference_sign(params, "secret")


def test_sign_excludes_sign_and_empty_values():
    client = TaobaoClient("appkey", "secret")
    base = {"a": "1", "b": "2"}
    with_extra = {"a": "1", "b": "2", "sign": "IGNORED", "c": ""}
    assert client.sign(base) == client.sign(with_extra)


def test_sign_is_uppercase_hex():
    client = TaobaoClient("appkey", "secret")
    signature = client.sign({"a": "1"})
    assert len(signature) == 32
    assert signature == signature.upper()