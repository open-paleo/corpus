"""A read that loses a page's table or most of its text must not replace it."""
from repair_table_pages import text_lost

TABLE = "| Bone | Length |\n|---|---|\n" + "| femur of the holotype | 368 |\n" * 20


def test_a_full_read_is_accepted():
    assert text_lost(TABLE, TABLE, "") is None
    assert text_lost(TABLE, "short", "femur of the holotype 368 " * 20) is None
    html = "<table>" + "<tr><td>femur of the holotype</td><td>368</td></tr>" * 20 + "</table>"
    assert text_lost(html, TABLE, "") is None


def test_a_lost_table_or_text_is_refused():
    assert "no table" in text_lost("## Volume I\n\n[ILLEGIBLE]\n" * 9, TABLE, "")
    short = "| Bone | Length |\n|---|---|\n| femur | [ILLEGIBLE] |\n"
    assert "letters and figures" in text_lost(short, TABLE, "")
    assert "letters and figures" in text_lost(short, "", "femur of the holotype 368 " * 20)
