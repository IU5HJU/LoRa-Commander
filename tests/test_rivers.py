"""Livello dei fiumi: tabella con la forma di quella del Centro Funzionale della Toscana."""
import unittest
from datetime import datetime

from lora_commander.hub import Hub
from lora_commander.quakes import Feed
from lora_commander.rivers import CET, HEADINGS, places, read_page
from lora_commander.storage import Store

from .test_hub import wait_for

HEAD = "html += '<th>Livelli</th>" + "".join(f"<th>{h}</th>" for h in HEADINGS) + "<th>Stato</th>';"
NOW = datetime(2026, 12, 28, 13, 20, tzinfo=CET).timestamp()


def row(code="T1", river="Arno", name="Ponte (GPRS)", second="5.50", first="3.00", level="0.89", flow="", changes=("-0.02", "-0.12", "-0.23"), when="28/12 13.15"):
    cells = [code, river, name, "FI", "-", "A3", second, first, level, flow, *changes, when, "", "1", "0", "", "", "", "", ""]
    return "x[0] = new Array(" + ",".join(f'"{c}"' for c in cells) + ");"


def read(*rows, now=NOW):
    return read_page("var x = new Array();" + "".join(rows) + HEAD, now, {"T1": (43.7, 11.2)})


class RiverTest(unittest.TestCase):
    def test_values(self):
        [r, other] = read(row(flow="101.30"), row(code="T2", name="S. Giovanni alla Vena valle (RADIO)", second="", first="", level="-9999"))
        self.assertEqual((r.river, r.name, r.level, r.first, r.second, r.flow), ("Arno", "Ponte", 0.89, 3.0, 5.5, 101.3))
        self.assertEqual(((r.change1, r.change3, r.change6), r.lat, NOW - r.ts), ((-0.02, -0.12, -0.23), 43.7, 300))
        self.assertEqual((other.name, other.level, other.state, other.lat), ("S. Giovanni alla Vena valle", None, "", None))

    def test_state_and_trend(self):
        for level, first, second, expected in (("2.99", "3.00", "5.50", "below"), ("3.00", "3.00", "5.50", "first"), ("5.50", "3.00", "5.50", "second"),
                                               ("9", "", "", ""), ("-5.30", "3.00", "4.50", "below"), ("6", "", "5.50", "second")):
            self.assertEqual(read(row(level=level, first=first, second=second))[0].state, expected, level)
        for change, expected in (("0.03", 1), ("0.02", 0), ("-0.02", 0), ("-0.03", -1), ("", 0)):
            self.assertEqual(read(row(changes=(change, "", "")))[0].trend, expected, change)

    def test_year_is_the_last_one_passed(self):
        new_year = datetime(2027, 1, 1, 0, 5, tzinfo=CET).timestamp()
        self.assertEqual(new_year - read(row(when="31/12 23.45"), now=new_year)[0].ts, 1200)
        self.assertEqual(new_year - read(row(when="01/01 00.00"), now=new_year)[0].ts, 300)

    def test_changed_page_is_refused(self):
        swapped = HEAD.replace("liv.2", "x").replace("liv.1", "liv.2").replace("x", "liv.1")
        for page in ("", HEAD, row(), row() + swapped, HEAD + row(when="ieri"), HEAD + row().replace('"FI",', "")):
            with self.assertRaises(ValueError):
                read_page(page, NOW, {})

    def test_positions(self):
        known = places()
        self.assertGreater(len(known), 190)
        self.assertTrue(all(42 < lat < 44.6 and 9.5 < lon < 12.6 for lat, lon in known.values()))

    def test_only_on_the_internet_map(self):
        hub = Hub([{"id": "a", "driver": "simulator", "options": {}}], Store())
        hub.feed = hub.vona = Feed(lambda: [])
        hub.rivers = Feed(lambda: read(row(level="4")))
        self.assertEqual((hub.snapshot()["rivers"], hub.snapshot()["river_feed"], hub.rivers.time), ([], None, None))
        hub.snapshot(internet=True)
        wait_for(lambda: hub.rivers.time)
        [r] = hub.snapshot(internet=True)["rivers"]
        self.assertEqual((r["state"], r["trend"], r["level"]), ("first", 0, 4.0))


if __name__ == "__main__":
    unittest.main()
