from src.core.security.hash_password import hash_password, verify_password


def test_password_hash_is_not_plain_text_and_verifies():
    raw = "Correct-Horse-Battery-123!"
    hashed = hash_password(raw)
    assert hashed != raw
    assert verify_password(raw, hashed) is True
    assert verify_password("wrong-password", hashed) is False
