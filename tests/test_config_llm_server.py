import json
import threading
import urllib.error
import urllib.request
from types import SimpleNamespace

import pytest

from consult_ai import llm
from consult_ai.__main__ import main
from consult_ai.config import ConfigError, parse_profile
from consult_ai.server import make_handler


def test_profile_validation():
    with pytest.raises(ConfigError, match="services"):
        parse_profile({"name": "A", "business": "B", "email_signature": "C"})
    base = {"name": "A", "business": "B", "email_signature": "C", "services": [
        {"key": "x", "name": "X", "summary": "s", "keywords": ["k"], "price": 0,
         "phases": [{"name": "p", "weeks": 1}]}]}
    with pytest.raises(ConfigError, match="price"):
        parse_profile(base)


def test_unknown_provider():
    with pytest.raises(llm.LLMError, match="unknown LLM_PROVIDER"):
        llm.get_provider("gemini")
    assert llm.get_provider("offline") is None


def _anthropic_with(response=None, error=None):
    p = llm.AnthropicProvider.__new__(llm.AnthropicProvider)
    p.model, p.effort, p.sent = "claude-opus-5-6", "medium", {}

    def create(**kwargs):
        p.sent.update(kwargs)
        if error:
            raise error
        return response

    p._client = SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(create=create)))
    return p


def test_anthropic_request_and_parse():
    resp = SimpleNamespace(stop_reason="end_turn",
                           content=[SimpleNamespace(type="text", text='{"a": 1}')])
    p = _anthropic_with(resp)
    assert p.complete_json("sys", "user", {"type": "object"}) == {"a": 1}
    assert p.sent["output_config"]["format"] == {"type": "json_schema", "schema": {"type": "object"}}
    assert p.sent["fallbacks"] == "default"
    assert p.sent["model"] == "claude-opus-5-6"


@pytest.mark.parametrize("stop", ["refusal", "max_tokens", "schema_enforcement_failed"])
def test_anthropic_unusable_stop_reasons(stop):
    p = _anthropic_with(SimpleNamespace(stop_reason=stop, content=[]))
    with pytest.raises(llm.LLMError, match=stop):
        p.complete_json("s", "u", {})


def test_anthropic_connection_error_becomes_llm_error():
    import anthropic
    # build the SDK's own exception without depending on its HTTP library
    err = anthropic.APIConnectionError.__new__(anthropic.APIConnectionError)
    Exception.__init__(err, "Connection error.")
    with pytest.raises(llm.LLMError, match="could not reach"):
        _anthropic_with(error=err).complete_json("s", "u", {})


def test_invalid_json_from_model():
    with pytest.raises(llm.LLMError, match="invalid JSON"):
        llm._loads("not json")
    with pytest.raises(llm.LLMError, match="not an object"):
        llm._loads("[1, 2]")


@pytest.fixture
def server(profile):
    from http.server import ThreadingHTTPServer
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(profile, "s3cret", "offline"))
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()
    httpd.server_close()


def _post(url, payload, secret="s3cret"):
    req = urllib.request.Request(url, data=json.dumps(payload).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "X-Webhook-Secret": secret})
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def test_server_intake_and_meeting(server, form, notes):
    status, body = _post(server + "/intake", form)
    assert status == 200
    assert body["brief"]["recommended_service"]["key"] == "ops-diagnostic"
    assert "£2,500" in body["proposal_markdown"]
    status, body = _post(server + "/meeting", {"notes": notes})
    assert status == 200
    assert body["email"]["body"].startswith("Hi Priya,")
    assert len(body["summary"]["actions"]) == 5


def test_server_rejects_bad_requests(server):
    assert _post(server + "/intake", {"Name": "x"}, secret="wrong")[0] == 401
    assert _post(server + "/intake", {"Name": "x"})[0] == 422
    assert _post(server + "/meeting", {"notes": ""})[0] == 400
    assert _post(server + "/nope", {"a": 1})[0] == 404
    with urllib.request.urlopen(server + "/health") as r:
        assert json.loads(r.read()) == {"ok": True}


def test_cli_end_to_end(tmp_path, monkeypatch):
    from conftest import ROOT
    monkeypatch.chdir(ROOT)
    monkeypatch.setenv("LLM_PROVIDER", "offline")
    out = tmp_path / "out"
    assert main(["--profile", "config/consultant.example.json", "intake",
                 "samples/intake-form.json", "--out", str(out), "--today", "2026-12-19"]) == 0
    assert main(["--profile", "config/consultant.example.json", "meeting",
                 "samples/meeting-notes.md", "--out", str(out)]) == 0
    names = sorted(p.name for p in out.iterdir())
    assert "intake-form.proposal.md" in names and "meeting-notes.followup-email.txt" in names
    assert main(["--profile", "missing.json", "check-config"]) == 1


def test_committed_samples_match_the_code(tmp_path, monkeypatch):
    """samples/output must be what the code produces today."""
    from conftest import ROOT
    monkeypatch.chdir(ROOT)
    monkeypatch.setenv("LLM_PROVIDER", "offline")
    out = tmp_path / "o"
    main(["--profile", "config/consultant.example.json", "intake", "samples/intake-form.json",
          "--out", str(out), "--today", "2026-12-19"])
    main(["--profile", "config/consultant.example.json", "intake", "samples/intake-pasted.txt",
          "--out", str(out), "--today", "2026-12-19"])
    main(["--profile", "config/consultant.example.json", "meeting", "samples/meeting-notes.md", "--out", str(out)])
    for f in out.iterdir():
        assert f.read_text() == (ROOT / "samples" / "output" / f.name).read_text(), f.name


def test_server_bad_meeting_date_is_a_clear_400(server, notes):
    for bad in ("2026-13-45", "next week", 20261224):
        status, body = _post(server + "/meeting", {"notes": notes, "date": bad})
        assert status == 400 and "2026-12-24" in body["error"], bad
    status, body = _post(server + "/meeting", {"notes": notes, "date": "2026-12-17"})
    assert status == 200 and body["summary"]["meeting_date"] == "2026-12-17"
