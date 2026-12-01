from edesk.normalize import canonicalize_url, normalize_title


def test_canonicalize_url_removes_tracking_and_session_params():
    url = "HTTPS://Example.COM/path/?b=2&utm_source=x&sid=abc&a=1"
    assert canonicalize_url(url) == "https://example.com/path?a=1&b=2"


def test_normalize_title_keeps_czech_diacritics():
    assert normalize_title("  Směna   pozemků v k. ú. Krč  ") == "směna pozemků v k. ú. krč"

