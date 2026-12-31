import io
import logging

from getmatics.logging_setup import RedactFilter, configure_logging, redact


def test_redact_hides_secret_query_values():
    url = (
        "GET https://graph.facebook.com/v25.0/oauth/access_token?client_id=123"
        "&client_secret=abc123&redirect_uri=x&code=AQxyz"
    )
    out = redact(url)
    assert "abc123" not in out and "AQxyz" not in out
    assert "client_id=123" in out and "client_secret=[redacted]" in out
    assert "Zq9" not in redact("/me?access_token=Zq9&appsecret_proof=Zq9")


def test_logs_never_carry_secrets():
    configure_logging("INFO")
    stream = io.StringIO()
    root = logging.getLogger()
    root.handlers[0].stream = stream
    logging.getLogger("getmatics.test").info("calling %s", "/x?client_secret=s3cr3t&a=1")
    logging.getLogger("httpx").info("HTTP Request: GET /x?access_token=t0k")
    out = stream.getvalue()
    assert "s3cr3t" not in out and "t0k" not in out and "a=1" in out
    access = logging.getLogger("uvicorn.access")
    assert any(isinstance(f, RedactFilter) for f in access.filters)


def test_access_log_lines_keep_their_arguments():
    """uvicorn's formatter unpacks them; dropping them broke the line instead."""
    args = ("1.2.3.4:5", "GET", "/reset-password/?token=s3cr3t", "1.1", 200)
    record = logging.LogRecord("uvicorn.access", 20, "", 0, '%s - "%s %s HTTP/%s" %d', args, None)
    RedactFilter().filter(record)
    assert len(record.args) == 5 and "s3cr3t" not in record.getMessage()
