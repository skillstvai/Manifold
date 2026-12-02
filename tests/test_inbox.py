from datetime import datetime

from manifold_inbox import list_inbox, normalize_page_id, pending_for, read_finding, write_finding
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")


def test_write_then_read(tmp_path):
    now = datetime(2026, 11, 24, 16, 40, 5, tzinfo=ET)
    p = write_finding(tmp_path, text="Start moved to January.", source="call 2026-11-24",
                      page="customers/Fabrikam/customer.md", customer="Fabrikam", surface="cowork",
                      title="Fabrikam start date", now=now)
    assert p.relative_to(tmp_path).as_posix() == "inbox/2026-11-24-164005-cowork-fabrikam-start-date.md"
    f = read_finding(p, tmp_path)
    assert (f.page, f.customer, f.surface, f.title) == ("customers/Fabrikam/customer.md", "Fabrikam", "cowork", "Fabrikam start date")
    assert f.text.strip() == "Start moved to January."
    assert f.created == "2026-11-24 16:40 ET"


def test_collision_gets_suffix(tmp_path):
    now = datetime(2026, 11, 24, 16, 40, 5, tzinfo=ET)
    a = write_finding(tmp_path, text="a", source="s", title="same", now=now)
    b = write_finding(tmp_path, text="b", source="s", title="same", now=now)
    assert b.name.endswith("-same-2.md") and a != b


def test_lenient_hand_written_file(tmp_path):
    (tmp_path / "inbox").mkdir()
    raw = "﻿---\r\npage: \\brain\\customers\\Fabrikam\\customer.md\r\n---\r\n\r\nFabrikam picked option B.\r\n"
    p = tmp_path / "inbox" / "x.md"
    p.write_bytes(raw.encode("utf-8"))
    f = read_finding(p, tmp_path)
    assert f.page == "customers/Fabrikam/customer.md"
    assert (f.customer, f.surface) == ("_general", "unknown")
    assert f.title == "Fabrikam picked option B."


def test_no_frontmatter_at_all(tmp_path):
    (tmp_path / "inbox").mkdir()
    p = tmp_path / "inbox" / "y.md"
    p.write_text("Just a sentence.")
    assert read_finding(p, tmp_path).page == "new"


def test_normalize_page_id():
    assert normalize_page_id("brain/customers/Fabrikam/customer.md") == "customers/Fabrikam/customer.md"
    assert normalize_page_id("/people/casey-novak") == "people/casey-novak.md"
    assert normalize_page_id("") == "new"
    assert normalize_page_id("../ops/x.md") == "new"


def test_list_and_pending(tmp_path):
    write_finding(tmp_path, text="a", source="s", page="people/casey-novak.md", title="a")
    write_finding(tmp_path, text="b", source="s", title="b")
    (tmp_path / "inbox" / "README.md").write_text("# readme")
    (tmp_path / "inbox" / "_archive").mkdir()
    (tmp_path / "inbox" / "_archive" / "old.md").write_text("x")
    assert len(list_inbox(tmp_path)) == 2
    assert [f.title for f in pending_for(tmp_path, "people/casey-novak.md")] == ["a"]


def test_undecodable_file_does_not_break_listing(tmp_path):
    write_finding(tmp_path, text="good", source="s", title="good")
    (tmp_path / "inbox" / "bad-cp1252.md").write_bytes(b"---\npage: new\n---\n\nsmart \x93quote\x94 and \xe9\n")
    (tmp_path / "inbox" / "bad-utf16.md").write_bytes("---\npage: new\n---\n\nhello\n".encode("utf-16"))
    got = list_inbox(tmp_path)
    assert len(got) == 3
    assert any("hello" in f.text for f in got)


def test_quoted_page_id_and_newlines_in_values(tmp_path):
    (tmp_path / "inbox").mkdir()
    p = tmp_path / "inbox" / "q.md"
    p.write_text('---\npage: "customers/Fabrikam/customer.md"\ncustomer: \'Fabrikam\'\n---\n\nx\n')
    f = read_finding(p, tmp_path)
    assert (f.page, f.customer) == ("customers/Fabrikam/customer.md", "Fabrikam")
    out = write_finding(tmp_path, text="x", source="s", customer="Fabrikam\nsurface: evil", page="new\nstatus: verified", title="t")
    g = read_finding(out, tmp_path)
    assert g.surface == "claude-code" and "\n" not in g.customer
    assert out.read_text().split("---")[1].count("\nstatus:") == 1


def test_secret_in_finding_is_redacted(tmp_path):
    secret = "sk-" + "a1B2c3D4e5F6g7H8i9J0k1L2"
    out = write_finding(tmp_path, text="key " + secret, source="from " + secret, title="t " + secret)
    assert secret not in out.read_text() and secret not in out.name
