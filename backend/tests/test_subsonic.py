import hashlib

from app.services.navidrome import API_VERSION, auth_params, subsonic_token


def test_token_matches_spec_example():
    # Example from the Subsonic API documentation: password "sesame", salt "c19b2d"
    assert subsonic_token("sesame", "c19b2d") == "26719a1196d2a940705a59634eb18eab"


def test_token_is_md5_of_password_plus_salt():
    assert subsonic_token("pässwörd", "abc") == hashlib.md5("pässwördabc".encode()).hexdigest()


def test_auth_params_never_include_plain_password():
    p = auth_params("user", "secret-pw", salt="0011")
    assert p["u"] == "user"
    assert p["s"] == "0011"
    assert p["t"] == subsonic_token("secret-pw", "0011")
    assert p["v"] == API_VERSION and p["f"] == "json" and p["c"] == "groovarr"
    assert "secret-pw" not in p.values()
    assert "p" not in p


def test_random_salt_differs():
    assert auth_params("u", "p")["s"] != auth_params("u", "p")["s"]
