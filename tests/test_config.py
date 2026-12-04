import json
import os
import re
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

import manifold_config as mc
from manifold_texts import DEFAULT_TEXTS


def write(tmp_path, **kw):
    base = {"brain_dir": str(tmp_path / "brain"), "owner_name": "Avery Stone", "timezone": "America/Chicago"}
    base.update(kw)
    p = tmp_path / "cfg.json"
    p.write_text(json.dumps({k: v for k, v in base.items() if v is not None}), encoding="utf-8")
    return p


def test_unset_env_is_a_clear_error(monkeypatch):
    monkeypatch.delenv("MANIFOLD_CONFIG", raising=False)
    with pytest.raises(mc.ConfigError, match="MANIFOLD_CONFIG is not set"):
        mc.load_config()


def test_missing_file_is_a_clear_error(tmp_path):
    with pytest.raises(mc.ConfigError, match="not found"):
        mc.load_config(tmp_path / "nope.json")


def test_bad_json_is_a_clear_error(tmp_path):
    p = tmp_path / "cfg.json"
    p.write_text("{not json", encoding="utf-8")
    with pytest.raises(mc.ConfigError, match="not valid JSON"):
        mc.load_config(p)


@pytest.mark.parametrize("key", ["brain_dir", "owner_name", "timezone"])
def test_each_required_key_is_named_when_missing(tmp_path, key):
    with pytest.raises(mc.ConfigError) as e:
        mc.load_config(write(tmp_path, **{key: None}))
    assert key in str(e.value) and "missing required" in str(e.value)


def test_blank_required_key_counts_as_missing(tmp_path):
    with pytest.raises(mc.ConfigError, match="owner_name"):
        mc.load_config(write(tmp_path, owner_name="  "))


def test_unknown_timezone_is_a_clear_error(tmp_path):
    with pytest.raises(mc.ConfigError, match="timezone"):
        mc.load_config(write(tmp_path, timezone="Mars/Olympus"))


def test_env_names_the_file(tmp_path, monkeypatch):
    monkeypatch.setenv("MANIFOLD_CONFIG", str(write(tmp_path)))
    assert mc.load_config()["owner_name"] == "Avery Stone"


def test_every_adapter_is_off_by_default(tmp_path):
    cfg = mc.load_config(write(tmp_path))
    for key in ("customers_dir", "customer_map_path", "d365_org", "catalog_path", "archive_dir", "claude_config_dir"):
        assert cfg[key] is None, key
    assert cfg["stores"] == [] and cfg["capture_scope"] == [] and cfg["known_domains"] == {}
    assert cfg["sources"] == {} and cfg["types"] == {} and cfg["catalog_map"] == {}


def test_defaults_are_not_shared_between_loads(tmp_path):
    a = mc.load_config(write(tmp_path))
    a["stores"].append("x")
    assert mc.load_config(write(tmp_path))["stores"] == []


def test_known_keys_cover_required_and_defaults():
    assert set(mc.KNOWN_KEYS) == set(mc.REQUIRED) | set(mc.DEFAULTS)
    assert mc.REQUIRED == ("brain_dir", "owner_name", "timezone")


def test_state_dir_default_and_override(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path / "home"))
    assert mc.state_dir(mc.load_config(write(tmp_path))) == tmp_path / "home" / ".manifold"
    assert mc.state_dir(mc.load_config(write(tmp_path, state_dir=str(tmp_path / "st")))) == tmp_path / "st"


def test_path_values_expand_home_and_env(tmp_path, monkeypatch):
    monkeypatch.setenv("MANIFOLD_TEST_ROOT", str(tmp_path / "root"))
    var = "%MANIFOLD_TEST_ROOT%" if os.name == "nt" else "$MANIFOLD_TEST_ROOT"
    cfg = mc.load_config(write(tmp_path, brain_dir="~/lib", state_dir=var + "/state"))
    assert cfg["brain_dir"] == os.path.expanduser("~/lib")
    assert Path(cfg["state_dir"]) == tmp_path / "root" / "state"


def test_bom_is_tolerated(tmp_path):
    p = write(tmp_path)
    p.write_bytes(b"\xef\xbb\xbf" + p.read_bytes())
    assert mc.load_config(p)["timezone"] == "America/Chicago"


def test_tz_and_suffix(tmp_path):
    cfg = mc.load_config(write(tmp_path))
    assert mc.tz(cfg) == ZoneInfo("America/Chicago") and mc.tz_suffix(cfg) == ""
    assert mc.tz_suffix(mc.load_config(write(tmp_path, timezone_label="CT"))) == " CT"


def test_text_fills_owner_and_org(tmp_path):
    cfg = mc.load_config(write(tmp_path, org_name="Contoso Ltd"))
    assert "Avery Stone's second brain" in mc.text(cfg, "mcp_instructions")
    assert "Page types: customer, engagement, person, pattern, document, note, offering and problem. " in mc.text(cfg, "mcp_instructions")
    assert "(Markdown pages: customer, engagement, person, pattern, document, note, offering and problem pages, plus inbox findings)" in mc.text(cfg, "mcp_search")
    assert mc.text(cfg, "catalog_boilerplate").startswith("> Generated from Contoso Ltd's offer catalog.")
    assert "Avery Stone and Claude" in mc.text(cfg, "summary_prompt")


def test_text_override_wins_and_braces_are_safe(tmp_path):
    cfg = mc.load_config(write(tmp_path, texts={"catalog_boilerplate": "> From {org_name} {not_a_key} {"}))
    assert mc.text(cfg, "catalog_boilerplate") == "> From your organization {not_a_key} {"


def test_unknown_text_name_raises(tmp_path):
    with pytest.raises(KeyError):
        mc.text(mc.load_config(write(tmp_path)), "nope")


def test_default_texts_name_nobody():
    for name, body in DEFAULT_TEXTS.items():
        left = re.sub(r"\{owner_name\}|\{org_name\}|\{page_types\}", "", body)
        assert "{" not in left, name
    assert {"mcp_instructions", "mcp_search", "mcp_search_private", "search_weak", "mcp_remember", "mcp_append_timeline",
            "remember_source", "timeline_source", "summary_prompt", "catalog_boilerplate",
            "generated_boilerplate"} == set(DEFAULT_TEXTS)


def test_store_list_forms(tmp_path):
    cfg = mc.load_config(write(tmp_path, stores=[str(tmp_path / "a"), {"path": str(tmp_path / "b"), "label": "work"}]))
    assert mc.store_list(cfg) == [("default", tmp_path / "a"), ("work", tmp_path / "b")]


def test_summarizer_excludes_adds_the_work_folder_form(tmp_path):
    cfg = mc.load_config(write(tmp_path, state_dir="/srv/brain", exclude_projects_containing=["scratch"]))
    assert mc.summarizer_excludes(cfg)[0] == "scratch"
    assert re.sub(r"[^A-Za-z0-9]", "-", str(Path("/srv/brain") / "work")) in mc.summarizer_excludes(cfg)


def test_apply_cli_config_sets_env_and_strips_the_flag(tmp_path, monkeypatch):
    monkeypatch.setenv("MANIFOLD_CONFIG", "replaced-below")   # so the change is undone after the test
    p = write(tmp_path)
    assert mc.apply_cli_config(["--config", str(p), "precompact"]) == ["precompact"]
    assert os.environ["MANIFOLD_CONFIG"] == str(p)
    assert mc.apply_cli_config(["--dry-run", "--config=" + str(p)]) == ["--dry-run"]
    assert mc.apply_cli_config(["--dry-run"]) == ["--dry-run"]
