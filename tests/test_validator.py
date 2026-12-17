from src.models import RawFetchResult, Target
from src.validator import validate

TARGET = Target(
    id="t", url="https://example.com", tier="tier_3_cloudflare",
    min_text_chars=100, must_contain_any=["hello world"], must_not_contain=["forbidden-marker"],
)


def res(body="", status=200, error=None):
    return RawFetchResult(vendor="x", profile="basic", api_http_status=status,
                          target_http_status=status, raw_body=body, error=error)


def good_body():
    return "<html><body><p>Hello world. " + "content " * 60 + "</p></body></html>"


def test_valid():
    v = validate(res(good_body()), TARGET)
    assert v.validation_status == "VALID"
    assert v.clean_text_chars > 100 and 0 < v.html_to_text_ratio <= 1


def test_cloudflare_fake_200_is_blocked_soft():
    body = "<html><head><title>Just a moment...</title></head><body>wait</body></html>"
    assert validate(res(body, 200), TARGET).validation_status == "BLOCKED_SOFT"


def test_turnstile_and_akamai_signatures():
    assert validate(res('<script src="https://challenges.cloudflare.com/turnstile/v0/api.js">'), TARGET).validation_status == "BLOCKED_SOFT"
    assert validate(res("<h1>Access Denied</h1> Reference #18.abc"), TARGET).validation_status == "BLOCKED_SOFT"


def test_generic_block_phrase_only_for_short_bodies():
    short = "<p>Please verify you are human</p>"
    assert validate(res(short), TARGET).validation_status == "BLOCKED_SOFT"
    long_ok = good_body() + "<p>verify you are human</p>" + "x" * 2500
    assert validate(res(long_ok), TARGET).validation_status == "VALID"


def test_custom_must_not_contain():
    assert validate(res(good_body() + " FORBIDDEN-marker"), TARGET).validation_status == "BLOCKED_SOFT"


def test_empty_spa_shell():
    v = validate(res('<html><body><div id="root"></div><script>var a=1;</script></body></html>'), TARGET)
    assert v.validation_status == "EMPTY_SPA_SHELL"


def test_enable_js_notice_is_shell():
    body = "<noscript>You need to enable JavaScript to run this app.</noscript>" + "x " * 400
    assert validate(res(body), TARGET).validation_status == "EMPTY_SPA_SHELL"


def test_missing_keyword_is_shell():
    body = "<p>" + "unrelated " * 60 + "</p>"
    assert validate(res(body), TARGET).validation_status == "EMPTY_SPA_SHELL"


def test_script_text_does_not_count():
    body = "<html><body><script>" + "hello world " * 200 + "</script></body></html>"
    assert validate(res(body), TARGET).validation_status == "EMPTY_SPA_SHELL"


def test_http_error_and_billable_flag():
    v = validate(res("nope", status=404), TARGET, bills_on_status=[404])
    assert v.validation_status == "HTTP_ERROR" and v.is_billable_failure
    v = validate(res("nope", status=403), TARGET, bills_on_status=[404])
    assert v.validation_status == "HTTP_ERROR" and not v.is_billable_failure


def test_network_error():
    assert validate(res(error="ReadTimeout"), TARGET).validation_status == "NETWORK_ERROR"


def test_api_level_error_unbilled_is_not_billable_failure():
    r = RawFetchResult(vendor="x", profile="basic", api_http_status=410, target_http_status=None, raw_body="gone")
    assert not validate(r, TARGET, bills_on_status=[410]).is_billable_failure
    r.billed_credits = 0
    assert not validate(r, TARGET, bills_on_status=[410]).is_billable_failure
    r.billed_credits = 5
    assert validate(r, TARGET, bills_on_status=[410]).is_billable_failure
