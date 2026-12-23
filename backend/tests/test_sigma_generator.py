import re
from types import SimpleNamespace
from urllib.parse import urlsplit

import pytest
import yaml

from app.services.sigma_generator import PLACEHOLDER, generate_sigma_rule
from app.services.tool_parsers import format_burp_pair_markdown

SQLI = "# SQLi\nThe endpoint `/admin/login.php` is open to SQL injection with `' OR 1=1--`."
PAGE = "HTTP/1.1 200 OK\r\nContent-Type: text/html\r\n\r\n<html><script src='/app.js'></script></html>"


def make(markdown="", requests=(), commands=(), response=PAGE):
    evidence = [
        SimpleNamespace(category="http_traffic", raw_content=format_burp_pair_markdown({"request": r, "response": response}))
        for r in requests
    ]
    result = generate_sigma_rule(
        title_override="Test", writeup_markdown=markdown, evidence_items=evidence,
        commands=[SimpleNamespace(command=c) for c in commands],
    )
    return yaml.safe_load(result["yaml"])


def field_hit(value, expected):
    for item in expected if isinstance(expected, list) else [expected]:
        if re.sub(r"\\([*?])", r"\1", item).lower() in value.lower():
            return True
    return False


def alerts(rule, method, address):
    """Applies the rule to one web server log entry."""
    url = urlsplit(address)
    log = {"cs-method": method, "cs-uri-stem": url.path, "cs-uri-query": url.query}

    def selection(sel):
        if isinstance(sel, list):
            return any(selection(s) for s in sel)
        return all(field_hit(log[key.split("|")[0]], expected) for key, expected in sel.items())

    detection = rule["detection"]
    return all(selection(detection[name]) for name in detection["condition"].split(" and "))


@pytest.mark.parametrize("query", ["id=1'%20OR%201=1--", "id=1%27%20or%201=1--", "id=1%27+OR+1=1--", "id=1%27%20OR%201%3D1--", "id=1' OR 1=1--"])
def test_catches_the_attack_from_the_writeup(query):
    rule = make(SQLI)
    assert alerts(rule, "GET", f"/admin/login.php?{query}")
    assert rule["level"] == "high"


@pytest.mark.parametrize("address", ["/admin/login.php", "/admin/login.php?id=1", "/index.html", "/search?q=black+or+white"])
def test_ignores_normal_visits(address):
    assert not alerts(make(SQLI), "GET", address)


@pytest.mark.parametrize("target", [
    "/item?id=1%20UNION%20ALL%20SELECT%201,2", "/view?file=../../../etc/passwd", "/img/../../../etc/passwd",
    "/fetch?url=http://169.254.169.254/latest/", "/q?s=%3Cscript%3Ealert(1)%3C/script%3E",
])
def test_catches_attacks_sent_from_burp(target):
    rule = make(requests=[f"GET {target} HTTP/1.1\r\nHost: target.test\r\n\r\n"])
    assert alerts(rule, "GET", target)
    assert rule["level"] == "high"
    assert not alerts(rule, "GET", target.split("?")[0].replace("../", "").replace("/etc/passwd", "/logo.png"))


def test_a_normal_response_is_not_an_attack():
    rule = make(requests=["GET /home?tab=1 HTTP/1.1\r\nHost: target.test\r\n\r\n"])
    assert "selection_payload" not in rule["detection"]
    assert rule["level"] == "low"
    assert not any("t1059" in tag or "command_and_control" in tag for tag in rule["tags"])


def test_says_when_the_attack_was_in_the_body():
    rule = make(requests=["POST /login HTTP/1.1\r\nHost: target.test\r\n\r\nuser=admin%27+OR+1=1--"])
    assert "request body" in rule["description"]
    assert rule["level"] == "low"


def test_uses_the_address_from_a_command():
    rule = make(commands=["curl 'http://target.test/item.php?id=1%27%20OR%20%271%27=%271'"])
    assert alerts(rule, "GET", "/item.php?id=1%27%20OR%20%271%27=%271")
    assert not alerts(rule, "GET", "/item.php?id=1")


def test_does_not_invent_indicators():
    rule = make("Nothing useful here yet.")
    assert rule["detection"]["selection_http"] == {"cs-uri-query|contains": PLACEHOLDER}
    assert rule["level"] == "informational"
    assert PLACEHOLDER in rule["description"]


def test_file_paths_are_not_web_pages():
    rule = make("Read `/etc/shadow` with:\n```bash\nsudo find . -exec /bin/sh \\;\n```")
    assert rule["logsource"]["category"] == "process_creation"
