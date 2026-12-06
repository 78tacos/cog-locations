import io
import json
import sys
import unittest
import urllib.error
from contextlib import redirect_stderr
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import refresh

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "sample_page.html"
JOSEPH_README = """# Church of God Map — Florida, the Southeast, South-Central, the Upper South, the Midwest, the Mid-Atlantic, the Northeast, northern New England, the Plains, the Mountain West, the Southwest, and the Pacific

A project I made because the official Church of God website is really not great when trying to find a location.

Updated monthly.

**Live map:** https://78tacos.github.io/cog-locations/
"""

# Snapshot of the Florida county names the directory already uses.
FLORIDA_COUNTY_FIPS = {
    "001": "Alachua",
    "003": "Baker",
    "005": "Bay",
    "007": "Bradford",
    "009": "Brevard",
    "011": "Broward",
    "013": "Calhoun",
    "015": "Charlotte",
    "017": "Citrus",
    "019": "Clay",
    "021": "Collier",
    "023": "Columbia",
    "027": "DeSoto",
    "029": "Dixie",
    "031": "Duval",
    "033": "Escambia",
    "035": "Flagler",
    "037": "Franklin",
    "039": "Gadsden",
    "041": "Gilchrist",
    "043": "Glades",
    "045": "Gulf",
    "047": "Hamilton",
    "049": "Hardee",
    "051": "Hendry",
    "053": "Hernando",
    "055": "Highlands",
    "057": "Hillsborough",
    "059": "Holmes",
    "061": "Indian River",
    "063": "Jackson",
    "065": "Jefferson",
    "067": "Lafayette",
    "069": "Lake",
    "071": "Lee",
    "073": "Leon",
    "075": "Levy",
    "077": "Liberty",
    "079": "Madison",
    "081": "Manatee",
    "083": "Marion",
    "085": "Martin",
    "086": "Miami-Dade",
    "087": "Monroe",
    "089": "Nassau",
    "091": "Okaloosa",
    "093": "Okeechobee",
    "095": "Orange",
    "097": "Osceola",
    "099": "Palm Beach",
    "101": "Pasco",
    "103": "Pinellas",
    "105": "Polk",
    "107": "Putnam",
    "109": "St. Johns",
    "111": "St. Lucie",
    "113": "Santa Rosa",
    "115": "Sarasota",
    "117": "Seminole",
    "119": "Sumter",
    "121": "Suwannee",
    "123": "Taylor",
    "125": "Union",
    "127": "Volusia",
    "129": "Wakulla",
    "131": "Walton",
    "133": "Washington",
}


def _church(**overrides):
    record = {
        "name": "Example",
        "pastor": "A Pastor",
        "address1": "1 Main Street",
        "address2": "",
        "city": "Tampa",
        "state": "FL",
        "zip": "33602",
        "phone": "(813) 555-0100",
        "website": "",
        "email": "office@example.com",
    }
    record.update(overrides)
    return record


class ParseSampleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = FIXTURE.read_text(encoding="utf-8")
        cls.churches = refresh.parse_churches(cls.html)
        cls.by_name = {}
        for church in cls.churches:
            cls.by_name.setdefault(church["name"], []).append(church)

    def test_saved_sample_parses_locator_fields(self):
        self.assertEqual(len(self.churches), 13)
        self.assertEqual(refresh.page_counts(self.html), (1, 10, 629))
        names = {church["name"] for church in self.churches}
        self.assertNotIn("FL", names)
        self.assertNotIn("629", names)

        first = self.by_name["103rd Street Church of God Corp"][0]
        self.assertEqual(first["pastor"], "Roger D Bolman Jr")
        self.assertEqual(first["address1"], "10356 103rd Street")
        self.assertEqual(first["address2"], "")
        self.assertEqual(first["city"], "Jacksonville")
        self.assertEqual(first["state"], "FL")
        self.assertEqual(first["zip"], "32210")
        self.assertEqual(first["phone"], "(904) 771-3045")
        self.assertEqual(first["website"], "103churchofgod.com")
        self.assertEqual(first["email"], "church103cog@gmail.com")

        temple = self.by_name["5th Avenue Temple"][0]
        self.assertEqual(temple["website"], "")
        self.assertEqual(temple["email"], "fifthavetemple@gmail.com")
        self.assertEqual(temple["address1"], "211 NW 5th Avenue")
        self.assertEqual(temple["address2"], "")
        self.assertEqual(temple["city"], "Fort Lauderdale")
        self.assertEqual(temple["zip"], "33311")

        abide = self.by_name["Abide Church"][0]
        self.assertEqual(abide["pastor"], "Giovanni Angel Munoz")
        self.assertEqual(abide["address1"], "913 Dew Bloom Road")
        self.assertEqual(abide["address2"], "")
        self.assertEqual(abide["city"], "Brandon")
        self.assertEqual(abide["state"], "FL")
        self.assertEqual(abide["zip"], "33511")
        self.assertEqual(abide["phone"], "(813) 681-6503")
        self.assertEqual(abide["website"], "")
        self.assertEqual(abide["email"], "abidechurchfl@gmail.com")

        altha = self.by_name["Altha"][0]
        self.assertEqual(altha["address1"], "26000 NE Fugua Circle")
        self.assertEqual(altha["address2"], "")
        self.assertEqual(altha["city"], "Altha")
        self.assertEqual(altha["zip"], "32421")

        alton = self.by_name["Alton"][0]
        self.assertEqual(alton["email"], "")
        self.assertEqual(alton["website"], "www.altonchurchofgod.org")
        self.assertEqual(alton["pastor"], "Jeremy Kyle Davis")

        largo = next(church for church in self.by_name["Abundant Life"] if church["city"] == "Largo")
        self.assertEqual(largo["pastor"], "Kirk A Carey")
        self.assertEqual(largo["address1"], "1550 S Belcher Road")
        self.assertEqual(largo["zip"], "33771")
        self.assertEqual(largo["phone"], "(727) 210-5433")
        self.assertEqual(largo["website"], "ALM.TV")
        self.assertEqual(largo["email"], "finance@alm.tv")

        nine = self.by_name["Nine Digit Chapel"][0]
        self.assertEqual(nine["pastor"], "Ada Example")
        self.assertEqual(nine["address1"], "1 Zip Road")
        self.assertEqual(nine["city"], "Tampa")
        self.assertEqual(nine["state"], "FL")
        self.assertEqual(nine["zip"], "33602")
        self.assertEqual(nine["phone"], "(813) 555-0199")
        self.assertEqual(nine["email"], "nine@example.com")

        quiet = self.by_name["Quiet Chapel"][0]
        self.assertEqual(quiet["pastor"], "")
        self.assertEqual(quiet["address1"], "15 Oak Street")
        self.assertEqual(quiet["address2"], "")
        self.assertEqual(quiet["city"], "Tampa")
        self.assertEqual(quiet["zip"], "33602")
        self.assertEqual(quiet["phone"], "(813) 555-0100")
        self.assertEqual(quiet["website"], "")
        self.assertEqual(quiet["email"], "")

        rock = self.by_name["Rock & River"][0]
        self.assertEqual(rock["pastor"], "")
        self.assertEqual(rock["address1"], "100 Main Street")
        self.assertEqual(rock["address2"], "Suite 4")
        self.assertEqual(rock["city"], "St Petersburg")
        self.assertEqual(rock["state"], "FL")
        self.assertEqual(rock["zip"], "33701")
        self.assertEqual(rock["phone"], "")
        self.assertEqual(rock["website"], "https://example.org/path")
        self.assertEqual(rock["email"], "")

        for church in self.churches:
            self.assertEqual(list(church), list(refresh.CONTACT_KEYS))
            self.assertEqual(church["state"], "FL")
            self.assertRegex(church["zip"], r"^\d{5}$")


class DirectoryRuleTests(unittest.TestCase):
    def test_city_groups_match_the_current_directory(self):
        churches = json.loads((ROOT / "churches.json").read_text(encoding="utf-8"))
        counties_by_state = {
            "FL": set(refresh.FL_COUNTY_FIPS.values()),
            "GA": set(refresh.COUNTY_FIPS_BY_STATE["13"].values()),
            "AL": set(refresh.COUNTY_FIPS_BY_STATE["01"].values()),
            "SC": set(refresh.COUNTY_FIPS_BY_STATE["45"].values()),
            "NC": set(refresh.COUNTY_FIPS_BY_STATE["37"].values()),
            "TN": set(refresh.COUNTY_FIPS_BY_STATE["47"].values()),
            "MS": set(refresh.COUNTY_FIPS_BY_STATE["28"].values()),
            "LA": set(refresh.COUNTY_FIPS_BY_STATE["22"].values()),
            "AR": set(refresh.COUNTY_FIPS_BY_STATE["05"].values()),
            "OK": set(refresh.COUNTY_FIPS_BY_STATE["40"].values()),
            "TX": set(refresh.COUNTY_FIPS_BY_STATE["48"].values()),
            "VA": set(refresh.COUNTY_FIPS_BY_STATE["51"].values()),
            "WV": set(refresh.COUNTY_FIPS_BY_STATE["54"].values()),
            "KY": set(refresh.COUNTY_FIPS_BY_STATE["21"].values()),
            "OH": set(refresh.COUNTY_FIPS_BY_STATE["39"].values()),
            "IN": set(refresh.COUNTY_FIPS_BY_STATE["18"].values()),
            "IL": set(refresh.COUNTY_FIPS_BY_STATE["17"].values()),
            "MI": set(refresh.COUNTY_FIPS_BY_STATE["26"].values()),
            "WI": set(refresh.COUNTY_FIPS_BY_STATE["55"].values()),
            "MN": set(refresh.COUNTY_FIPS_BY_STATE["27"].values()),
            "IA": set(refresh.COUNTY_FIPS_BY_STATE["19"].values()),
            "MO": set(refresh.COUNTY_FIPS_BY_STATE["29"].values()),
            "PA": set(refresh.COUNTY_FIPS_BY_STATE["42"].values()),
            "MD": set(refresh.COUNTY_FIPS_BY_STATE["24"].values()),
            "DE": set(refresh.COUNTY_FIPS_BY_STATE["10"].values()),
            "NJ": set(refresh.COUNTY_FIPS_BY_STATE["34"].values()),
            "NY": set(refresh.COUNTY_FIPS_BY_STATE["36"].values()),
            "CT": set(refresh.COUNTY_FIPS_BY_STATE["09"].values()),
            "RI": set(refresh.COUNTY_FIPS_BY_STATE["44"].values()),
            "MA": set(refresh.COUNTY_FIPS_BY_STATE["25"].values()),
            "ME": set(refresh.COUNTY_FIPS_BY_STATE["23"].values()),
            "KS": set(refresh.COUNTY_FIPS_BY_STATE["20"].values()),
            "CO": set(refresh.COUNTY_FIPS_BY_STATE["08"].values()),
            "AZ": set(refresh.COUNTY_FIPS_BY_STATE["04"].values()),
            "NM": set(refresh.COUNTY_FIPS_BY_STATE["35"].values()),
            "CA": set(refresh.COUNTY_FIPS_BY_STATE["06"].values()),
            "OR": set(refresh.COUNTY_FIPS_BY_STATE["41"].values()),
            "WA": set(refresh.COUNTY_FIPS_BY_STATE["53"].values()),
            "AK": set(refresh.COUNTY_FIPS_BY_STATE["02"].values()),
            "HI": set(refresh.COUNTY_FIPS_BY_STATE["15"].values()),
            "VT": set(refresh.COUNTY_FIPS_BY_STATE["50"].values()),
            "NH": set(refresh.COUNTY_FIPS_BY_STATE["33"].values()),
            "ND": set(refresh.COUNTY_FIPS_BY_STATE["38"].values()),
            "SD": set(refresh.COUNTY_FIPS_BY_STATE["46"].values()),
            "NE": set(refresh.COUNTY_FIPS_BY_STATE["31"].values()),
            "MT": set(refresh.COUNTY_FIPS_BY_STATE["30"].values()),
            "WY": set(refresh.COUNTY_FIPS_BY_STATE["56"].values()),
            "ID": set(refresh.COUNTY_FIPS_BY_STATE["16"].values()),
            "UT": set(refresh.COUNTY_FIPS_BY_STATE["49"].values()),
            "NV": set(refresh.COUNTY_FIPS_BY_STATE["32"].values()),
        }
        for church in churches:
            self.assertEqual(refresh.city_group_for(church["city"]), church["city_group"])
            if church.get("county"):
                self.assertIn(church["county"], counties_by_state[church["state"]])
        self.assertEqual(refresh.city_group_for("St Petersburg"), "Saint Petersburg")
        self.assertEqual(refresh.city_group_for("St. Petersburg"), "Saint Petersburg")
        self.assertEqual(refresh.city_group_for("Brandenton"), "Bradenton")
        self.assertEqual(refresh.city_group_for("Tampa"), "Tampa")

    def test_unchanged_address_reuses_saved_coordinates(self):
        existing = [
            {
                **_church(pastor="Old Name"),
                "lat": 27.930365515933,
                "lng": -82.271565015116,
                "approx": False,
                "county": "Hillsborough",
                "city_group": "Tampa",
            }
        ]
        parsed = [_church(pastor="New Name", phone="(813) 555-0199")]
        census = {refresh.address_key(parsed[0]): (1.0, 2.0, "Polk")}
        resolved = refresh.resolve_locations(parsed, existing, census, {})
        self.assertEqual(len(resolved), 1)
        self.assertEqual(resolved[0]["pastor"], "New Name")
        self.assertEqual(resolved[0]["phone"], "(813) 555-0199")
        self.assertEqual(resolved[0]["lat"], 27.930365515933)
        self.assertEqual(resolved[0]["lng"], -82.271565015116)
        self.assertFalse(resolved[0]["approx"])
        self.assertEqual(resolved[0]["county"], "Hillsborough")
        self.assertEqual(list(resolved[0]), list(refresh.SCHEMA_KEYS))

    def test_zip_center_fallback_is_approximate(self):
        parsed = [_church(address1="PO Box 1", zip="33572", city="Apollo Beach")]
        centroids = {"33572": (27.766168, -82.400285)}
        resolved = refresh.resolve_locations(parsed, [], {}, centroids)
        self.assertEqual(resolved[0]["lat"], 27.766168)
        self.assertEqual(resolved[0]["lng"], -82.400285)
        self.assertTrue(resolved[0]["approx"])
        self.assertEqual(resolved[0]["county"], "")
        self.assertEqual(resolved[0]["city_group"], "Apollo Beach")

    def test_census_match_sets_county_and_is_not_approximate(self):
        parsed = [_church()]
        key = refresh.address_key(parsed[0])
        resolved = refresh.resolve_locations(parsed, [], {key: (27.95, -82.46, "Hillsborough")}, {})
        self.assertEqual(resolved[0]["lat"], 27.95)
        self.assertEqual(resolved[0]["lng"], -82.46)
        self.assertFalse(resolved[0]["approx"])
        self.assertEqual(resolved[0]["county"], "Hillsborough")

    def test_new_churches_append_after_the_existing_order(self):
        existing = [
            _church(name="Zulu", address1="9 Zulu Road"),
            _church(name="Alpha", address1="1 Alpha Road"),
        ]
        incoming = [
            _church(name="Alpha", address1="1 Alpha Road", pastor="Updated"),
            _church(name="Bravo", address1="2 Bravo Road"),
            _church(name="Cedar", address1="3 Cedar Road"),
        ]
        ordered = refresh.order_churches(incoming, existing)
        self.assertEqual([church["name"] for church in ordered], ["Alpha", "Bravo", "Cedar"])
        self.assertEqual(ordered[0]["pastor"], "Updated")

    def test_target_county_fips(self):
        self.assertEqual(refresh.FL_COUNTY_FIPS["057"], "Hillsborough")
        self.assertEqual(refresh.FL_COUNTY_FIPS["103"], "Pinellas")
        self.assertEqual(refresh.FL_COUNTY_FIPS["101"], "Pasco")
        self.assertEqual(refresh.FL_COUNTY_FIPS["081"], "Manatee")
        self.assertEqual(refresh.FL_COUNTY_FIPS["115"], "Sarasota")
        self.assertEqual(refresh.county_from_fips("12", "057"), "Hillsborough")
        self.assertEqual(refresh.county_from_fips("12", "086"), "Miami-Dade")
        self.assertEqual(refresh.county_from_fips("12", "109"), "St. Johns")
        self.assertEqual(refresh.county_from_fips("12", "027"), "DeSoto")
        self.assertEqual(refresh.county_from_fips("13", "121"), "Fulton")
        self.assertEqual(refresh.county_from_fips("13", "051"), "Chatham")
        self.assertEqual(refresh.county_from_fips("01", "001"), "Autauga")
        self.assertEqual(refresh.county_from_fips("22", "071"), "Orleans")
        self.assertEqual(refresh.county_from_fips("05", "119"), "Pulaski")
        self.assertEqual(refresh.county_from_fips("40", "109"), "Oklahoma")
        self.assertEqual(refresh.county_from_fips("48", "201"), "Harris")
        self.assertEqual(refresh.county_from_fips("51", "013"), "Arlington")
        self.assertEqual(refresh.county_from_fips("51", "760"), "Richmond city")
        self.assertEqual(refresh.county_from_fips("54", "039"), "Kanawha")
        self.assertEqual(refresh.county_from_fips("21", "067"), "Fayette")
        self.assertEqual(refresh.county_from_fips("21", "111"), "Jefferson")
        self.assertNotIn("Parish", refresh.county_from_fips("22", "071"))
        self.assertNotIn("County", refresh.county_from_fips("51", "760"))
        self.assertEqual(refresh.FL_COUNTY_FIPS, FLORIDA_COUNTY_FIPS)

    def test_parse_national_county_snippet(self):
        text = "GA,13,121,Fulton County,H1\nFL,12,057,Hillsborough County,H1\nLA,22,071,Orleans Parish,H6\n"
        states, counties = refresh.parse_national_county(text)
        self.assertEqual(states, {"GA": "13", "FL": "12", "LA": "22"})
        self.assertEqual(counties["13"]["121"], "Fulton")
        self.assertEqual(counties["12"]["057"], "Hillsborough")
        self.assertEqual(counties["22"]["071"], "Orleans")


class FormatTests(unittest.TestCase):
    def test_census_batch_parser_keeps_florida_matches(self):
        text = "\n".join(
            [
                '"1","913 Dew Bloom Road, Brandon, FL, 33511","Match","Exact","913 DEW BLOOM RD, BRANDON, FL, 33511","-82.271565015116,27.930365515933","651206055","R","12","057","013312","3026"',
                '"2","PO Box 3226, Apollo Beach, FL, 33572","No_Match"',
                '"3","1 Peachtree St, Atlanta, GA, 30303","Match","Exact","1 PEACHTREE ST, ATLANTA, GA, 30303","-84.3,33.7","1","L","13","121","000100","1000"',
                '"4","1 Main, Tampa, FL, 33602","Match","Non_Exact","1 MAIN, TAMPA, FL, 33602","-82.45,27.95","9","L","12","57","000100","1000"',
            ]
        )
        hits = refresh.parse_census_batch(text, {"12"})
        self.assertEqual(set(hits), {"1", "4"})
        self.assertEqual(hits["1"], (27.930365515933, -82.271565015116, "Hillsborough"))
        self.assertEqual(hits["4"][2], "Hillsborough")

    def test_census_batch_requires_an_explicit_state_filter(self):
        text = '"3","1 Peachtree St, Atlanta, GA, 30303","Match","Exact","1 PEACHTREE ST, ATLANTA, GA, 30303","-84.3,33.7","1","L","13","121","000100","1000"'
        with self.assertRaises(TypeError):
            refresh.parse_census_batch(text)
        with self.assertRaises(TypeError):
            refresh.parse_census_batch(text, None)
        with self.assertRaises(TypeError):
            refresh.geocode_addresses([], None)

    def test_geocode_addresses_drops_a_hit_outside_the_church_state(self):
        florida = _church(name="Florida Chapel", address1="1 Florida St")
        georgia = _church(
            name="Georgia Chapel",
            state="GA",
            address1="1 Peachtree St",
            city="Atlanta",
            zip="30303",
        )
        allow_lists: list[set[str]] = []

        def fake_post(churches, benchmark="Public_AR_Current", vintage="Current_Current"):
            rows = []
            for index, _church_row in enumerate(churches, start=1):
                rows.append(
                    f'"{index}","x","Match","Exact","x","-84.3,33.7","1","L","13","121","0","1"'
                )
            return "\n".join(rows)

        original_post = refresh._post_census
        original_parse = refresh.parse_census_batch

        def spy_parse(text, state_fips):
            allow_lists.append(set(state_fips))
            return original_parse(text, state_fips)

        refresh._post_census = fake_post
        refresh.parse_census_batch = spy_parse
        try:
            hits = refresh.geocode_addresses(
                [florida, georgia],
                refresh.state_fips_for(["FL", "GA"]),
                sleep=lambda _seconds: None,
            )
        finally:
            refresh._post_census = original_post
            refresh.parse_census_batch = original_parse
        self.assertEqual(allow_lists, [{"12"}, {"13"}])
        self.assertNotIn(refresh.address_key(florida), hits)
        self.assertEqual(hits[refresh.address_key(georgia)], (33.7, -84.3, "Fulton"))

    def test_census_batch_parser_keeps_requested_non_florida_matches(self):
        text = "\n".join(
            [
                '"1","913 Dew Bloom Road, Brandon, FL, 33511","Match","Exact","913 DEW BLOOM RD, BRANDON, FL, 33511","-82.271565015116,27.930365515933","651206055","R","12","057","013312","3026"',
                '"3","1 Peachtree St, Atlanta, GA, 30303","Match","Exact","1 PEACHTREE ST, ATLANTA, GA, 30303","-84.3,33.7","1","L","13","121","000100","1000"',
            ]
        )
        florida_only = refresh.parse_census_batch(text, refresh.state_fips_for(["FL"]))
        both = refresh.parse_census_batch(text, refresh.state_fips_for(["FL", "GA"]))
        self.assertEqual(set(florida_only), {"1"})
        self.assertEqual(set(both), {"1", "3"})
        self.assertEqual(both["3"], (33.7, -84.3, "Fulton"))

    def test_census_csv_quotes_commas(self):
        encoded = refresh.census_csv([_church(address1="100 Main Street, Apt 2", address2="Suite 4")])
        self.assertIn(b'"100 Main Street, Apt 2 Suite 4"', encoded)

    def test_gazetteer_pipe_and_tab(self):
        piped = "GEOID|GEOIDFQ|INTPTLAT|INTPTLONG\n33511|860Z200US33511|27.909778|-82.295738\n"
        tabbed = "GEOID\tALAND\tINTPTLAT\tINTPTLONG\n33572\t1\t27.766168\t-82.400285\n"
        self.assertEqual(refresh.parse_gazetteer(piped)["33511"], (27.909778, -82.295738))
        self.assertEqual(refresh.parse_gazetteer(tabbed)["33572"], (27.766168, -82.400285))

    def test_geonames_uses_the_first_postal_coordinate(self):
        text = (
            "US\t34272\tLaurel\tFlorida\tFL\tSarasota\t115\t\t\t27.147\t-82.4255\t4\n"
            "US\t34272\tOther\tFlorida\tFL\tSarasota\t115\t\t\t1\t2\t4\n"
        )
        self.assertEqual(refresh.parse_geonames(text)["34272"], (27.147, -82.4255))

    def test_writers_match_the_pages_files(self):
        churches = json.loads((ROOT / "churches.json").read_text(encoding="utf-8"))
        self.assertEqual(refresh.render_json(churches), (ROOT / "churches.json").read_text(encoding="utf-8"))
        self.assertEqual(refresh.render_js(churches), (ROOT / "churches.js").read_text(encoding="utf-8"))
        self.assertTrue((ROOT / "churches.js").read_text(encoding="utf-8").startswith("const CHURCHES="))
        self.assertTrue((ROOT / "churches.js").read_text(encoding="utf-8").endswith("];"))

    def test_pages_entrypoints_stay_at_the_repo_root(self):
        index = (ROOT / "index.html").read_text(encoding="utf-8")
        directory = (ROOT / "directory.html").read_text(encoding="utf-8")
        self.assertIn('src="churches.js"', index)
        self.assertIn('src="churches.js"', directory)
        self.assertIn('href="directory.html"', index)
        self.assertIn('href="index.html"', directory)

    def test_readme_keeps_josephs_opening(self):
        text = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertTrue(text.startswith(JOSEPH_README))
        self.assertIn("https://78tacos.github.io/cog-locations/", text)
        self.assertIn("scripts/refresh.py", text)
        self.assertIn(
            "A project I made because the official Church of God website is really not great when trying to find a location.",
            text,
        )
        self.assertIn(
            "The published directory now includes Florida, the Southeast states (Georgia, Alabama, South Carolina, North Carolina, Tennessee, and Mississippi), the South-Central states (Louisiana, Arkansas, Oklahoma, and Texas), the Upper South states (Virginia, West Virginia, and Kentucky), the Midwest states (Ohio, Indiana, Illinois, Michigan, Wisconsin, Minnesota, Iowa, and Missouri), the Mid-Atlantic states (Pennsylvania, Maryland, Delaware, and New Jersey), the Northeast states (New York, Connecticut, Rhode Island, and Massachusetts), the northern New England states (Vermont, New Hampshire, and Maine), the Plains states (North Dakota, South Dakota, Nebraska, and Kansas), the Mountain states (Montana, Wyoming, Colorado, Idaho, and Utah), the Southwest states (Arizona, New Mexico, and Nevada), and the Pacific states (California, Oregon, Washington, Alaska, and Hawaii).",
            text,
        )
        self.assertIn("`python3 scripts/refresh.py FL GA AL SC NC TN MS LA AR OK TX VA WV KY OH IN IL MI WI MN IA MO PA MD DE NJ NY CT RI MA VT NH ME ND SD NE KS MT WY CO ID UT AZ NM NV CA OR WA AK HI` rebuilds it.", text)
        self.assertIn(
            "```bash\npython3 scripts/refresh.py FL GA AL SC NC TN MS LA AR OK TX VA WV KY OH IN IL MI WI MN IA MO PA MD DE NJ NY CT RI MA VT NH ME ND SD NE KS MT WY CO ID UT AZ NM NV CA OR WA AK HI\n```",
            text,
        )
        self.assertNotIn("`python3 scripts/refresh.py FL GA AL SC NC TN MS LA AR OK TX VA WV KY OH IN IL MI WI MN IA MO PA MD DE NJ`", text)
        self.assertNotIn("```bash\npython3 scripts/refresh.py\n```", text)
        self.assertIn("https://78tacos.github.io/cog-locations/", text)
        self.assertNotIn("stay Florida-only", text)
        self.assertNotIn("Florida and Georgia (pilot)", text)
        self.assertNotIn("https://78tacos.github.io/florida-churches/", text)


class CensusBatchRetryTests(unittest.TestCase):
    def _response(self, status, content_type, body):
        class Response:
            def __init__(self):
                self.status = status
                self.headers = {"Content-Type": content_type}
                self._body = body

            def read(self):
                return self._body

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

        return Response()

    def test_backoff_caps(self):
        self.assertEqual(
            [refresh.census_batch_backoff(index) for index in range(5)],
            [5, 10, 20, 40, 60],
        )

    def test_non_csv_census_200_is_retried_then_parsed(self):
        calls = []
        sleeps = []
        html = ("<html>" + ("x" * 400) + "UNIQUE-TAIL-MARKER").encode()
        csv_body = (
            b'"1","x","Match","Exact","x","-82.45,27.95","9","L","12","057","0","1"\n'
        )

        def fake_urlopen(request, timeout=60):
            calls.append((request.full_url, timeout))
            if len(calls) < 3:
                return self._response(200, "text/html; charset=utf-8", html)
            return self._response(200, "text/csv", csv_body)

        original = refresh.urllib.request.urlopen
        refresh.urllib.request.urlopen = fake_urlopen
        stderr = io.StringIO()
        church = _church()
        try:
            with redirect_stderr(stderr):
                hits = refresh.geocode_addresses(
                    [church],
                    refresh.state_fips_for(["FL"]),
                    sleep=sleeps.append,
                )
        finally:
            refresh.urllib.request.urlopen = original
        log = stderr.getvalue()
        self.assertEqual(len(calls), 3)
        self.assertEqual(calls[0][0], refresh.CENSUS_BATCH_URL)
        self.assertEqual(sleeps, [5, 10])
        self.assertIn("HTTP 200", log)
        self.assertIn("content-type=text/html; charset=utf-8", log)
        self.assertIn("<html>", log)
        self.assertNotIn("UNIQUE-TAIL-MARKER", log)
        self.assertIn("attempt 1/5", log)
        self.assertIn("attempt 2/5", log)
        self.assertEqual(
            hits[refresh.address_key(church)],
            (27.95, -82.45, "Hillsborough"),
        )

    def test_persistent_non_csv_falls_through_to_fallbacks(self):
        calls = []
        sleeps = []

        def fake_urlopen(request, timeout=60):
            calls.append(request.full_url)
            body = b'{"error":"temporarily unavailable"}'
            return self._response(200, "application/json", body)

        def nominatim(church, street):
            return (27.1, -82.4, "Hillsborough")

        def rejected(church, street):
            raise AssertionError(street)

        original_open = refresh.urllib.request.urlopen
        original_chain = refresh.GEOCODER_CHAIN
        refresh.urllib.request.urlopen = fake_urlopen
        refresh.GEOCODER_CHAIN = (
            ("census", lambda church, street: None, 0),
            ("nominatim", nominatim, 0),
            ("arcgis", rejected, 0),
        )
        stderr = io.StringIO()
        church = _church()
        try:
            with redirect_stderr(stderr):
                hits = refresh.geocode_addresses(
                    [church],
                    refresh.state_fips_for(["FL"]),
                    sleep=sleeps.append,
                )
                self.assertEqual(hits, {})
                self.assertEqual(len(calls), refresh.CENSUS_BATCH_ATTEMPTS)
                self.assertEqual(sleeps, [5, 10, 20, 40])
                placed = refresh.fallback_geocode(church, sleep=lambda _seconds: None)
        finally:
            refresh.urllib.request.urlopen = original_open
            refresh.GEOCODER_CHAIN = original_chain
        log = stderr.getvalue()
        self.assertIn("HTTP 200", log)
        self.assertIn("content-type=application/json", log)
        self.assertIn("temporarily unavailable", log)
        self.assertIn("fallback geocoders", log)
        self.assertEqual(placed, (27.1, -82.4, "Hillsborough", "nominatim", False))
        saved = refresh.make_record(church, 27.5, -82.2, False, "Hillsborough")
        [kept] = refresh.resolve_locations([church], [saved], {}, {"33602": (27.9, -82.3)})
        self.assertFalse(kept["approx"])
        self.assertEqual(kept["lat"], 27.5)
        [centroid] = refresh.resolve_locations([church], [], {}, {"33602": (27.9, -82.3)})
        self.assertTrue(centroid["approx"])
        self.assertEqual((centroid["lat"], centroid["lng"]), (27.9, -82.3))

    def test_census_transport_error_does_not_escape_geocode_addresses(self):
        sleeps = []

        def fake_urlopen(request, timeout=60):
            raise urllib.error.URLError("census down")

        original_open = refresh.urllib.request.urlopen
        original_sleep = refresh.time.sleep
        refresh.urllib.request.urlopen = fake_urlopen
        refresh.time.sleep = lambda _seconds: None
        church = _church()
        try:
            hits = refresh.geocode_addresses(
                [church],
                refresh.state_fips_for(["FL"]),
                sleep=sleeps.append,
            )
        finally:
            refresh.urllib.request.urlopen = original_open
            refresh.time.sleep = original_sleep
        self.assertEqual(hits, {})
        self.assertEqual(sleeps, [])

    def _two_states(self):
        florida = _church()
        georgia = _church(
            name="Georgia Chapel",
            state="GA",
            address1="1 Peachtree St",
            city="Atlanta",
            zip="30303",
        )
        return [florida, georgia]

    def test_exhausted_chunk_skips_later_census_batches(self):
        calls = []
        sleeps = []

        def fake_urlopen(request, timeout=60):
            calls.append(request.full_url)
            return self._response(200, "text/html", b"<html>no batch</html>")

        original = refresh.urllib.request.urlopen
        refresh.urllib.request.urlopen = fake_urlopen
        stderr = io.StringIO()
        try:
            with redirect_stderr(stderr):
                hits = refresh.geocode_addresses(
                    self._two_states(),
                    refresh.state_fips_for(["FL", "GA"]),
                    sleep=sleeps.append,
                )
        finally:
            refresh.urllib.request.urlopen = original
        self.assertEqual(hits, {})
        self.assertEqual(len(calls), refresh.CENSUS_BATCH_ATTEMPTS)
        self.assertEqual(sleeps, [5, 10, 20, 40, refresh.REQUEST_INTERVAL_SECONDS])
        log = stderr.getvalue()
        self.assertIn("after 5 attempts", log)
        self.assertIn("Census batch skipped for 1 addresses (exhausted)", log)

    def test_retry_budget_skips_the_rest_of_the_run(self):
        calls = []
        sleeps = []
        clock = {"now": 0.0}

        def fake_urlopen(request, timeout=60):
            calls.append(request.full_url)
            clock["now"] += refresh.CENSUS_BATCH_RETRY_BUDGET_SECONDS
            return self._response(200, "text/html", b"<html>slow</html>")

        original_open = refresh.urllib.request.urlopen
        original_clock = refresh.time.monotonic
        refresh.urllib.request.urlopen = fake_urlopen
        refresh.time.monotonic = lambda: clock["now"]
        stderr = io.StringIO()
        try:
            with redirect_stderr(stderr):
                hits = refresh.geocode_addresses(
                    self._two_states(),
                    refresh.state_fips_for(["FL", "GA"]),
                    sleep=sleeps.append,
                )
        finally:
            refresh.urllib.request.urlopen = original_open
            refresh.time.monotonic = original_clock
        self.assertEqual(hits, {})
        self.assertEqual(len(calls), 1)
        self.assertEqual(sleeps, [refresh.REQUEST_INTERVAL_SECONDS])
        log = stderr.getvalue()
        self.assertIn("retry budget reached", log)
        self.assertIn("Census batch skipped for 1 addresses (budget)", log)
        self.assertNotIn("after 5 attempts", log)


class FallbackGeocodeTests(unittest.TestCase):
    def _chain(self, census=None, nominatim=None, arcgis=None):
        def wrap(value):
            def geocoder(church, street):
                if isinstance(value, Exception):
                    raise value
                return value
            return geocoder
        return (("census", wrap(census), 0), ("nominatim", wrap(nominatim), 0), ("arcgis", wrap(arcgis), 0))

    def _run(self, church, **kw):
        original = refresh.GEOCODER_CHAIN
        refresh.GEOCODER_CHAIN = self._chain(**kw)
        try:
            return refresh.fallback_geocode(church, sleep=lambda _: None)
        finally:
            refresh.GEOCODER_CHAIN = original

    def test_street_candidates(self):
        self.assertEqual(refresh.street_candidates(_church(address1="PO Box 476")), [])
        self.assertEqual(
            refresh.street_candidates(_church(address1="2523 US Hwy 27 S Suite 202")),
            ["2523 US Hwy 27 S Suite 202", "2523 US Hwy 27 S"],
        )
        self.assertEqual(
            refresh.street_candidates(_church(address1="PO Box 1", address2="12 Oak Street")),
            ["12 Oak Street"],
        )
        self.assertEqual(refresh.street_candidates(_church(address1="Grace Chapel")), [])

    def test_has_house_number_requires_a_leading_number(self):
        self.assertTrue(refresh.has_house_number(_church(address1="10356 103rd Street")))
        self.assertTrue(refresh.has_house_number(_church(address1="2523 US Hwy 27 S Suite 202")))
        self.assertTrue(refresh.has_house_number(_church(address1="211 NW 5th Avenue")))
        self.assertTrue(refresh.has_house_number(_church(address1="123A Main Street")))
        self.assertFalse(refresh.has_house_number(_church(address1="1st Street")))
        self.assertFalse(refresh.has_house_number(_church(address1="21st Avenue")))
        self.assertFalse(refresh.has_house_number(_church(address1="US 62")))
        self.assertFalse(refresh.has_house_number(_church(address1="4th and Pine Street")))
        self.assertFalse(refresh.has_house_number(_church(address1="10th Street")))
        self.assertFalse(refresh.has_house_number(_church(address1="22nd Street")))
        self.assertFalse(refresh.has_house_number(_church(address1="80 and Elm Street")))
        self.assertFalse(refresh.has_house_number(_church(address1="4 and Pine")))
        self.assertFalse(refresh.has_house_number(_church(address1="4 & Pine")))
        self.assertFalse(refresh.has_house_number(_church(address1="80 & Elm Street")))
        self.assertTrue(refresh.has_house_number(_church(address1="1501Trent Boulevard")))
        self.assertFalse(refresh.has_house_number(_church(address1="County Road 49 and Highway 278")))
        self.assertFalse(refresh.has_house_number(_church(address1="PO Box 476")))
        self.assertFalse(refresh.has_house_number(_church(address1="Grace Chapel")))
        # Geocoder queries still include the ordinal and route lines.
        self.assertEqual(refresh.street_candidates(_church(address1="1st Street")), ["1st Street"])
        self.assertEqual(refresh.street_candidates(_church(address1="US 62")), ["US 62"])

    def test_ordinal_and_route_use_the_zip_center_not_a_streetint_hit(self):
        cases = [
            (_church(address1="1st Street", city="Sweetwater", state="TX", zip="79556"), 32.4708, -100.4057, 32.4600, -100.3900, "Nolan"),
            (_church(address1="US 62", city="Princeton", state="KY", zip="42445"), 37.1092, -87.8819, 37.1000, -87.8700, "Caldwell"),
            (_church(address1="4th and Pine Street", city="Sweetwater", state="TX", zip="79556"), 32.4708, -100.4057, 32.4600, -100.3900, "Nolan"),
            (_church(address1="80 and Elm Street", city="LaBelle", state="FL", zip="33975"), 26.7617, -81.4384, 26.7500, -81.4200, "Hendry"),
            (_church(address1="4 & Pine", city="Sweetwater", state="TX", zip="79556"), 32.4708, -100.4057, 32.4600, -100.3900, "Nolan"),
        ]
        for church, lat, lng, clat, clng, county in cases:
            old = refresh.make_record(church, lat, lng, False, county)
            hits = {refresh.address_key(church): (lat, lng, county, False)}
            centroids = {church["zip"]: (clat, clng)}
            [record] = refresh.resolve_locations([church], [old], hits, centroids)
            self.assertTrue(record["approx"], church["address1"])
            self.assertEqual((record["lat"], record["lng"]), (clat, clng), church["address1"])
            self.assertEqual(record["county"], "")
            [kept] = refresh.resolve_locations([church], [old], hits, {})
            self.assertFalse(kept["approx"], church["address1"])
            self.assertEqual(kept["lat"], lat)

    def test_glued_house_number_keeps_the_street_hit(self):
        church = _church(address1="1501Trent Boulevard", city="Lexington", state="KY", zip="40515")
        old = refresh.make_record(church, 37.91, -84.41, True, "Fayette")
        hits = {refresh.address_key(church): (37.99, -84.45, "Fayette", False)}
        centroids = {"40515": (37.91, -84.41)}
        [record] = refresh.resolve_locations([church], [old], hits, centroids)
        self.assertFalse(record["approx"])
        self.assertEqual((record["lat"], record["lng"], record["county"]), (37.99, -84.45, "Fayette"))

    def test_city_spelling_fixed(self):
        self.assertEqual(refresh.clean_city("Brandenton"), "Bradenton")

    def test_connecticut_fallback_keeps_the_pin_and_uses_the_legacy_county(self):
        church = _church(state="CT", city="Norwalk", zip="06856", address1="10 Main Street")
        seen: list[tuple[float, float, set[str]]] = []

        def lookup(lat, lng, allowed):
            seen.append((lat, lng, set(allowed)))
            return "Fairfield"

        original = refresh.county_for_point
        refresh.county_for_point = lookup
        try:
            hit = self._run(church, census=None, nominatim=(41.12, -73.41, "Western Connecticut"))
        finally:
            refresh.county_for_point = original
        self.assertEqual(hit, (41.12, -73.41, "Fairfield", "nominatim", False))
        self.assertEqual(seen, [(41.12, -73.41, {"09"})])

    def test_first_exact_match_wins(self):
        hit = self._run(_church(), census=None, nominatim=(27.0, -82.0, "Pasco"), arcgis=(1.0, 1.0, "X"))
        self.assertEqual(hit, (27.0, -82.0, "Pasco", "nominatim", False))

    def test_po_box_only_is_not_geocoded(self):
        self.assertIsNone(self._run(_church(address1="PO Box 9"), census=(27.0, -82.0, "Pasco")))

    def test_ambiguous_matches_stay_approximate_at_middle(self):
        points = [(27.7199, -82.4366, "Hillsborough"), (27.7202, -82.4321, "Hillsborough")]
        hit = self._run(_church(), census=refresh.Ambiguous(points))
        self.assertTrue(hit[4])
        self.assertEqual(hit[3], "ambiguous-street")
        self.assertAlmostEqual(hit[0], 27.72005, places=4)

    def test_pick_rejects_distant_matches(self):
        with self.assertRaises(refresh.Ambiguous):
            refresh._pick([(27.7199, -82.4366, ""), (27.7202, -82.4321, "")])
        self.assertEqual(refresh._pick([(27.0, -82.0, "A"), (27.0001, -82.0, "A")]), (27.0, -82.0, "A"))

    def test_same_place_requires_zip_or_city(self):
        church = _church(city="Brandenton", zip="34207")
        self.assertTrue(refresh._same_place(church, "34207", ""))
        self.assertTrue(refresh._same_place(church, "", "Bradenton"))
        self.assertFalse(refresh._same_place(church, "33602", "Tampa"))

    def test_numberless_address_stays_at_the_zip_center(self):
        church = _church(
            address1="Church Street at Cain Avenue",
            city="Russellville",
            state="AR",
            zip="72802",
        )
        old = refresh.make_record(church, 35.3036, -93.1224, False, "Pope")
        hits = {refresh.address_key(church): (35.3036, -93.1224, "Pope", False)}
        centroids = {"72802": (35.2781, -93.1334)}
        [record] = refresh.resolve_locations([church], [old], hits, centroids)
        self.assertTrue(record["approx"])
        self.assertEqual(record["lat"], 35.2781)
        self.assertEqual(record["lng"], -93.1334)
        self.assertEqual(record["county"], "")
        [kept] = refresh.resolve_locations([church], [old], hits, {})
        self.assertFalse(kept["approx"])
        self.assertEqual(kept["lat"], 35.3036)

    def test_saved_approx_pin_is_replaced_by_new_exact_hit(self):
        church = _church()
        old = dict(refresh.make_record(church, 1.0, 2.0, True, ""))
        hits = {refresh.address_key(church): (27.5, -82.5, "Hillsborough", False)}
        [record] = refresh.resolve_locations([church], [old], hits, {})
        self.assertEqual((record["lat"], record["approx"], record["county"]), (27.5, False, "Hillsborough"))


class StatewideTests(unittest.TestCase):
    def test_every_county_is_kept_and_unplaced_records_stay_listed(self):
        churches = [
            _church(name="Miami", city="Miami", zip="33101", address1="1 A St"),
            _church(name="Nowhere", city="Gone", zip="99999", address1="PO Box 1"),
        ]
        hits = {refresh.address_key(churches[0]): (25.77, -80.19, "Miami-Dade", False)}
        records = refresh.resolve_locations(churches, [], hits, {})
        self.assertEqual([r["name"] for r in records], ["Miami", "Nowhere"])
        self.assertEqual(records[0]["county"], "Miami-Dade")
        self.assertIsNone(records[1]["lat"])
        self.assertFalse(refresh.has_pin(records[1]))
        self.assertFalse(hasattr(refresh, "keep_church"))

    def test_missing_county_filled_from_point_lookup_only_for_pins(self):
        pinned = refresh.make_record(_church(), 28.0, -82.0, True, "")
        unpinned = refresh.make_record(_church(), None, None, False, "")
        known = refresh.make_record(_church(), 28.3, -82.4, False, "Pasco")
        calls = []
        refresh.fill_missing_counties(
            [pinned, unpinned, known],
            lookup=lambda lat, lng, allowed=None: calls.append((lat, lng, set(allowed))) or "Polk",
            sleep=lambda _: None,
        )
        self.assertEqual([pinned["county"], unpinned["county"], known["county"]], ["Polk", "", "Pasco"])
        self.assertEqual(calls, [(28.0, -82.0, {"12"})])

    def test_missing_georgia_county_uses_georgia_fips(self):
        pinned = refresh.make_record(
            _church(state="GA", city="Atlanta", zip="30303"), 33.7, -84.3, False, ""
        )
        calls = []
        refresh.fill_missing_counties(
            [pinned],
            lookup=lambda lat, lng, allowed=None: calls.append(set(allowed)) or "Fulton",
            sleep=lambda _: None,
        )
        self.assertEqual(calls, [{"13"}])
        self.assertEqual(pinned["county"], "Fulton")

    def test_missing_upper_south_county_uses_that_states_fips(self):
        cases = [
            ("VA", "Richmond", "23219", 37.54, -77.43, "51", "Richmond city"),
            ("WV", "Charleston", "25301", 38.35, -81.63, "54", "Kanawha"),
            ("KY", "Lexington", "40507", 38.04, -84.50, "21", "Fayette"),
        ]
        for state, city, zip_code, lat, lng, fips, county in cases:
            pinned = refresh.make_record(
                _church(state=state, city=city, zip=zip_code), lat, lng, False, ""
            )
            calls = []
            refresh.fill_missing_counties(
                [pinned],
                lookup=lambda lat, lng, allowed=None, calls=calls: calls.append(set(allowed)) or county,
                sleep=lambda _: None,
            )
            self.assertEqual(calls, [{fips}], state)
            self.assertEqual(pinned["county"], county, state)

    def test_missing_louisiana_county_uses_louisiana_fips(self):
        pinned = refresh.make_record(
            _church(state="LA", city="New Orleans", zip="70112"), 29.95, -90.07, False, ""
        )
        calls = []
        refresh.fill_missing_counties(
            [pinned],
            lookup=lambda lat, lng, allowed=None: calls.append(set(allowed)) or "Orleans",
            sleep=lambda _: None,
        )
        self.assertEqual(calls, [{"22"}])
        self.assertEqual(pinned["county"], "Orleans")

    def test_short_zip4_still_parses_city_state_and_five_digit_zip(self):
        html = (
            "<p><b>Cornerstone Church of God</b></p><p>Pastor: Chad Edward Balentine</p>"
            "<p>804 Lake Road</p><p>Dyersburg, TN, 38025-152</p>"
            "<p>Phone: (731) 285-1577</p>"
            "<p><b>The Carpenters House</b></p><p>Pastor: Robert E Coburn</p>"
            "<p>3055 US Hwy 31 North</p><p>Marbury, AL, 36051-302</p>"
            "<p>Phone: (205) 217-2600</p>"
        )
        churches = refresh.parse_churches(html)
        self.assertEqual(
            [(c["name"], c["city"], c["state"], c["zip"], c["address2"]) for c in churches],
            [
                ("Cornerstone Church of God", "Dyersburg", "TN", "38025", ""),
                ("The Carpenters House", "Marbury", "AL", "36051", ""),
            ],
        )

    def test_four_digit_zip_still_parses_city_and_state(self):
        html = (
            "<p><b>Masihi</b></p><p>Pastor: Peter John Alam</p>"
            "<p>3201 Meadow Drive</p><p>Rolling Meadows, IL, 6007</p>"
            "<p>Church Email: Peterjalam@gmail.com</p>"
        )
        churches = refresh.parse_churches(html)
        self.assertEqual(len(churches), 1)
        church = churches[0]
        self.assertEqual(church["address1"], "3201 Meadow Drive")
        self.assertEqual(church["address2"], "")
        self.assertEqual(church["city"], "Rolling Meadows")
        self.assertEqual(church["state"], "IL")
        self.assertEqual(church["zip"], "6007")

    def test_record_without_zip_is_kept_when_it_has_contact_data(self):
        html = (
            "<p><b>North Miami Avenue</b></p><p>Pastor: Jane Doe</p>"
            "<p>Phone: (305) 555-0100</p><p><b>Next</b></p><p>1 Main St</p><p>Miami, FL, 33101</p>"
        )
        names = [c["name"] for c in refresh.parse_churches(html)]
        self.assertEqual(names, ["North Miami Avenue", "Next"])


class CensusStateFilterTests(unittest.TestCase):
    def _response(self, counties, zip_code="33602", city="Tampa", lat=27.95, lng=-82.45):
        payload = {
            "result": {
                "addressMatches": [
                    {
                        "addressComponents": {"zip": zip_code, "city": city},
                        "coordinates": {"x": lng, "y": lat},
                        "geographies": {"Counties": counties},
                    }
                ],
                "geographies": {"Counties": counties},
            }
        }
        return json.dumps(payload).encode()

    def test_connecticut_point_lookup_uses_the_2020_counties(self):
        urls: list[str] = []

        def fake(url, **kwargs):
            urls.append(url)
            return self._response([{"STATE": "09", "COUNTY": "001"}])

        original = refresh.request_bytes
        refresh.request_bytes = fake
        try:
            county = refresh.county_for_point(41.1112, -73.4204, refresh.state_fips_for(["CT"]))
        finally:
            refresh.request_bytes = original
        self.assertEqual(county, "Fairfield")
        self.assertEqual(refresh.county_from_fips("09", "009"), "New Haven")
        self.assertIn("benchmark=Public_AR_Census2020", urls[0])
        self.assertIn("vintage=Census2020_Census2020", urls[0])
        self.assertEqual(refresh.census_benchmark(refresh.state_fips_for(["FL"])), ("Public_AR_Current", "Current_Current"))

    def test_point_lookup_skips_other_states_unless_asked(self):
        raw = self._response(
            [
                {"STATE": "13", "COUNTY": "121"},
                {"STATE": "12", "COUNTY": "057"},
            ]
        )
        original = refresh.request_bytes
        refresh.request_bytes = lambda url, **kwargs: raw
        try:
            self.assertEqual(refresh.county_for_point(27.95, -82.45), "Hillsborough")
            self.assertEqual(refresh.county_for_point(33.7, -84.3, {"13"}), "Fulton")
            self.assertEqual(
                refresh.county_for_point(33.7, -84.3, refresh.state_fips_for(["GA"])),
                "Fulton",
            )
        finally:
            refresh.request_bytes = original

    def test_oneline_county_follows_the_church_state(self):
        def fake(url, **kwargs):
            if "Peachtree" in url:
                return self._response(
                    [{"STATE": "13", "COUNTY": "121"}],
                    zip_code="30303",
                    city="Atlanta",
                    lat=33.7,
                    lng=-84.3,
                )
            if "Other" in url:
                return self._response([{"STATE": "12", "COUNTY": "57"}])
            return self._response([{"STATE": "13", "COUNTY": "121"}])

        original = refresh.request_bytes
        refresh.request_bytes = fake
        try:
            florida_hit = refresh.census_oneline(_church(), "9 Other Road")
            outside = refresh.census_oneline(_church(), "1 Main Street")
            georgia = refresh.census_oneline(
                _church(state="GA", city="Atlanta", zip="30303", address1="1 Peachtree St"),
                "1 Peachtree St",
            )
        finally:
            refresh.request_bytes = original
        self.assertEqual(florida_hit, (27.95, -82.45, "Hillsborough"))
        self.assertIsNone(outside)
        self.assertEqual(georgia, (33.7, -84.3, "Fulton"))

    def test_same_place_enforces_state_when_provided(self):
        church = _church(city="Canton", state="IL", zip="44709")
        self.assertTrue(refresh._same_place(church, "44709", "Canton", state="IL"))
        self.assertTrue(refresh._same_place(church, "", "Canton", state="Illinois"))
        self.assertFalse(refresh._same_place(church, "44709", "Canton", state="OH"))
        self.assertFalse(refresh._same_place(church, "44709", "Canton", state=""))

    def test_census_oneline_rejects_out_of_state_even_with_matching_city_and_zip(self):
        church = _church(
            name="IDD Evangelio Completo Canton",
            address1="2140 Cleveland Avenue NW",
            city="Canton",
            state="IL",
            zip="44709",
        )
        ohio_payload = json.dumps(
            {
                "result": {
                    "addressMatches": [
                        {
                            "addressComponents": {"zip": "44709", "city": "Canton", "state": "OH"},
                            "coordinates": {"x": -81.382582662683, "y": 40.821864554297},
                            "geographies": {"Counties": [{"STATE": "39", "COUNTY": "151"}]},
                        }
                    ]
                }
            }
        ).encode()
        missing_state_payload = json.dumps(
            {
                "result": {
                    "addressMatches": [
                        {
                            "addressComponents": {"zip": "44709", "city": "Canton"},
                            "coordinates": {"x": -81.382582662683, "y": 40.821864554297},
                            "geographies": {"Counties": []},
                        }
                    ]
                }
            }
        ).encode()
        original = refresh.request_bytes
        try:
            refresh.request_bytes = lambda url, **kwargs: ohio_payload
            self.assertIsNone(refresh.census_oneline(church, church["address1"]))
            refresh.request_bytes = lambda url, **kwargs: missing_state_payload
            self.assertIsNone(refresh.census_oneline(church, church["address1"]))
        finally:
            refresh.request_bytes = original

    def test_nominatim_rejects_out_of_state_and_accepts_own_state(self):
        church = _church(address1="100 Main St", city="Springfield", state="IL", zip="62701")
        out_of_state = json.dumps(
            [
                {
                    "lat": "37.2090",
                    "lon": "-93.2923",
                    "address": {
                        "house_number": "100",
                        "city": "Springfield",
                        "county": "Greene County",
                        "state": "Missouri",
                        "ISO3166-2-lvl4": "US-MO",
                        "postcode": "65806",
                    },
                }
            ]
        ).encode()
        missing_state = json.dumps(
            [
                {
                    "lat": "39.7817",
                    "lon": "-89.6501",
                    "address": {
                        "house_number": "100",
                        "city": "Springfield",
                        "county": "Sangamon County",
                        "postcode": "62701",
                    },
                }
            ]
        ).encode()
        in_state = json.dumps(
            [
                {
                    "lat": "39.7817",
                    "lon": "-89.6501",
                    "address": {
                        "house_number": "100",
                        "city": "Springfield",
                        "county": "Sangamon County",
                        "state": "Illinois",
                        "ISO3166-2-lvl4": "US-IL",
                        "postcode": "62701",
                    },
                }
            ]
        ).encode()
        original = refresh.request_bytes
        try:
            refresh.request_bytes = lambda url, **kwargs: out_of_state
            self.assertIsNone(refresh.nominatim(church, church["address1"]))
            refresh.request_bytes = lambda url, **kwargs: missing_state
            self.assertIsNone(refresh.nominatim(church, church["address1"]))
            refresh.request_bytes = lambda url, **kwargs: in_state
            self.assertEqual(
                refresh.nominatim(church, church["address1"]),
                (39.7817, -89.6501, "Sangamon"),
            )
        finally:
            refresh.request_bytes = original

    def test_arcgis_requests_region_fields_and_rejects_out_of_state(self):
        church = _church(address1="100 Main St", city="Cleveland", state="TN", zip="37311")
        urls: list[str] = []
        mixed_candidates = json.dumps(
            {
                "candidates": [
                    {
                        "score": 100,
                        "location": {"x": -81.6944, "y": 41.4993},
                        "attributes": {
                            "Addr_type": "PointAddress",
                            "Postal": "44114",
                            "City": "Cleveland",
                            "Region": "Ohio",
                            "RegionAbbr": "OH",
                            "Subregion": "Cuyahoga County",
                        },
                    },
                    {
                        "score": 95,
                        "location": {"x": -84.8766, "y": 35.1595},
                        "attributes": {
                            "Addr_type": "PointAddress",
                            "Postal": "37311",
                            "City": "Cleveland",
                            "Region": "Tennessee",
                            "RegionAbbr": "TN",
                            "Subregion": "Bradley County",
                        },
                    },
                ]
            }
        ).encode()
        out_of_state_only = json.dumps(
            {
                "candidates": [
                    {
                        "score": 100,
                        "location": {"x": -81.6944, "y": 41.4993},
                        "attributes": {
                            "Addr_type": "PointAddress",
                            "Postal": "37311",
                            "City": "Cleveland",
                            "Region": "Ohio",
                            "RegionAbbr": "OH",
                            "Subregion": "Cuyahoga County",
                        },
                    }
                ]
            }
        ).encode()
        missing_region = json.dumps(
            {
                "candidates": [
                    {
                        "score": 100,
                        "location": {"x": -84.8766, "y": 35.1595},
                        "attributes": {
                            "Addr_type": "PointAddress",
                            "Postal": "37311",
                            "City": "Cleveland",
                            "Subregion": "Bradley County",
                        },
                    }
                ]
            }
        ).encode()

        def fake(payload):
            def inner(url, **kwargs):
                urls.append(url)
                return payload
            return inner

        original = refresh.request_bytes
        try:
            refresh.request_bytes = fake(mixed_candidates)
            self.assertEqual(
                refresh.arcgis(church, church["address1"]),
                (35.1595, -84.8766, "Bradley"),
            )
            refresh.request_bytes = fake(out_of_state_only)
            self.assertIsNone(refresh.arcgis(church, church["address1"]))
            refresh.request_bytes = fake(missing_region)
            self.assertIsNone(refresh.arcgis(church, church["address1"]))
        finally:
            refresh.request_bytes = original
        self.assertIn("Region", urls[0])
        self.assertIn("RegionAbbr", urls[0])


class MultiStateCliTests(unittest.TestCase):
    def test_default_is_florida(self):
        self.assertEqual(refresh.parse_states([]), ["FL"])
        self.assertEqual(refresh.region_label(["FL"]), "Florida")
        self.assertEqual(refresh.min_expected_count(["FL"]), refresh.MIN_STATEWIDE)
        self.assertEqual(refresh.state_fips_for(["FL"]), {"12"})

    def test_normalizes_dedupes_and_keeps_order(self):
        self.assertEqual(refresh.parse_states(["fl"]), ["FL"])
        self.assertEqual(refresh.parse_states(["fl", "GA", "FL"]), ["FL", "GA"])
        self.assertEqual(refresh.region_label(["FL", "GA"]), "FL and GA")
        self.assertEqual(refresh.min_expected_count(["FL", "GA"]), refresh.MIN_STATEWIDE)
        self.assertEqual(refresh.min_expected_count(["FL", "GA", "AL"]), refresh.MIN_STATEWIDE)
        self.assertEqual(refresh.state_fips_for(["FL", "GA"]), {"12", "13"})

    def test_rejects_unknown_state_codes(self):
        with self.assertRaises(SystemExit):
            refresh.parse_states(["FX"])
        with self.assertRaises(SystemExit):
            refresh.parse_states(["FL", "ZZ"])

    def test_locator_url_uses_the_requested_state(self):
        florida = refresh.locator_page_url("FL", 0)
        georgia = refresh.locator_page_url("GA", 10)
        self.assertIn("state=FL", florida)
        self.assertIn("int_cur_position=0", florida)
        self.assertIn("mode=citystate_search", florida)
        self.assertIn("state=GA", georgia)
        self.assertIn("int_cur_position=10", georgia)
        self.assertTrue(florida.startswith(refresh.LOCATOR_URL))

    def test_fetch_churches_requests_the_given_state(self):
        urls: list[str] = []

        def fake_request(url, **kwargs):
            urls.append(url)
            return b"<html>Results 1 to 1 of 1</html>"

        original = refresh.request_bytes
        refresh.request_bytes = fake_request
        try:
            refresh.fetch_churches(0, "GA")
            refresh.fetch_churches(0, "FL")
        finally:
            refresh.request_bytes = original
        self.assertIn("state=GA", urls[0])
        self.assertIn("state=FL", urls[1])

    def test_fetch_states_combines_and_pauses_between_states(self):
        calls: list[tuple[float, str]] = []
        sleeps: list[float] = []

        def fake_fetch(delay, state="FL"):
            calls.append((delay, state))
            return [_church(name=state, state=state, address1=f"1 {state} Street")]

        original = refresh.fetch_churches
        refresh.fetch_churches = fake_fetch
        try:
            combined = refresh.fetch_states(3, ["FL", "GA"], sleep=sleeps.append)
        finally:
            refresh.fetch_churches = original
        self.assertEqual(calls, [(3, "FL"), (3, "GA")])
        self.assertEqual(sleeps, [3])
        self.assertEqual([church["state"] for church in combined], ["FL", "GA"])
        self.assertEqual(len(refresh.dedupe(combined)), 2)

    def _published_texas(self, count: int) -> list[dict]:
        return [
            _church(name=f"Saved TX {i}", state="TX", city="Houston", address1=f"{i} Saved Ave", zip="77002")
            for i in range(1, count + 1)
        ]

    def test_published_state_returning_zero_keeps_old_rows(self):
        florida = [_church(name=f"FL {i}", address1=f"{i} Main Street") for i in range(1, 201)]
        saved = self._published_texas(20)
        stderr = io.StringIO()
        with redirect_stderr(stderr):
            merged = refresh.keep_published_rows(["FL", "TX"], florida, saved)
        self.assertEqual([church["name"] for church in merged if church["state"] == "TX"], [church["name"] for church in saved])
        self.assertEqual(len([church for church in merged if church["state"] == "FL"]), len(florida))
        log = stderr.getvalue()
        self.assertIn("TX", log)
        self.assertIn("fresh 0", log)
        self.assertIn("kept 20", log)

    def test_published_state_returning_five_keeps_old_rows(self):
        florida = [_church(name=f"FL {i}", address1=f"{i} Main Street") for i in range(1, 201)]
        fresh_texas = [
            _church(name=f"Fresh TX {i}", state="TX", city="Houston", address1=f"{i} Fresh Ave", zip="77002")
            for i in range(1, 6)
        ]
        saved = self._published_texas(20)
        stderr = io.StringIO()
        with redirect_stderr(stderr):
            merged = refresh.keep_published_rows(["FL", "TX"], florida + fresh_texas, saved)
        texas_names = [church["name"] for church in merged if church["state"] == "TX"]
        self.assertEqual(texas_names, [church["name"] for church in saved])
        self.assertFalse(any(name.startswith("Fresh TX") for name in texas_names))
        log = stderr.getvalue()
        self.assertIn("TX", log)
        self.assertIn("fresh 5", log)
        self.assertIn("kept 20", log)

    def test_blank_state_row_from_an_iowa_fetch_is_tagged_ia(self):
        html = (
            "<p>Results 1 to 1 of 1</p>"
            "<p><b>Capitol Church</b></p><p>Pastor: A Pastor</p>"
            "<p>1 Main Street</p><p>Des Moines IA 50309</p>"
            "<p>Phone: (515) 555-0100</p>"
        )
        original = refresh.request_bytes
        refresh.request_bytes = lambda url, **kwargs: html.encode("iso-8859-1")
        stderr = io.StringIO()
        try:
            with redirect_stderr(stderr):
                churches = refresh.fetch_churches(0, "IA")
        finally:
            refresh.request_bytes = original
        self.assertEqual(len(churches), 1)
        self.assertEqual(churches[0]["state"], "IA")
        self.assertEqual(churches[0]["name"], "Capitol Church")
        self.assertIn("Backfilled 1 blank-state IA rows", stderr.getvalue())

    def test_short_iowa_run_with_blank_states_keeps_saved_rows_once(self):
        saved = [
            _church(
                name=f"IA {i}",
                state="IA",
                city="Des Moines",
                address1=f"{i} Main Street",
                zip="50309",
            )
            for i in range(1, 4)
        ]
        blocks = ["<p>Results 1 to 3 of 3</p>"]
        for church in saved:
            blocks.append(
                f"<p><b>{church['name']}</b></p><p>Pastor: A Pastor</p>"
                f"<p>{church['address1']}</p><p>Des Moines IA 50309</p>"
                "<p>Phone: (515) 555-0100</p>"
            )
        html = "".join(blocks)
        original = refresh.request_bytes
        refresh.request_bytes = lambda url, **kwargs: html.encode("iso-8859-1")
        try:
            fresh = refresh.dedupe(refresh.fetch_churches(0, "IA"))
        finally:
            refresh.request_bytes = original
        self.assertTrue(all(church["state"] == "IA" for church in fresh))
        self.assertLess(len(fresh), refresh.MIN_PER_STATE)
        merged = refresh.keep_published_rows(["IA"], fresh, saved)
        self.assertEqual([church["name"] for church in merged], [church["name"] for church in saved])
        self.assertEqual(len(merged), len({church["name"] for church in merged}))

    def test_published_five_fresh_seven_publishes_seven(self):
        saved = self._published_texas(5)
        fresh = [
            _church(name=f"Fresh TX {i}", state="TX", city="Houston", address1=f"{i} Fresh Ave", zip="77002")
            for i in range(1, 8)
        ]
        merged = refresh.keep_published_rows(["TX"], fresh, saved)
        self.assertEqual([church["name"] for church in merged], [church["name"] for church in fresh])

    def test_published_five_fresh_three_keeps_five(self):
        saved = self._published_texas(5)
        fresh = [
            _church(name=f"Fresh TX {i}", state="TX", city="Houston", address1=f"{i} Fresh Ave", zip="77002")
            for i in range(1, 4)
        ]
        stderr = io.StringIO()
        with redirect_stderr(stderr):
            merged = refresh.keep_published_rows(["TX"], fresh, saved)
        self.assertEqual([church["name"] for church in merged], [church["name"] for church in saved])
        self.assertIn("fresh 3", stderr.getvalue())
        self.assertIn("kept 5", stderr.getvalue())

    def test_published_five_fresh_zero_keeps_five(self):
        saved = self._published_texas(5)
        stderr = io.StringIO()
        with redirect_stderr(stderr):
            merged = refresh.keep_published_rows(["TX"], [], saved)
        self.assertEqual([church["name"] for church in merged], [church["name"] for church in saved])
        self.assertIn("fresh 0", stderr.getvalue())
        self.assertIn("kept 5", stderr.getvalue())

    def test_published_forty_fresh_ten_keeps_forty(self):
        saved = self._published_texas(40)
        fresh = [
            _church(name=f"Fresh TX {i}", state="TX", city="Houston", address1=f"{i} Fresh Ave", zip="77002")
            for i in range(1, 11)
        ]
        self.assertLess(len(fresh), refresh.MIN_PER_STATE)
        stderr = io.StringIO()
        with redirect_stderr(stderr):
            merged = refresh.keep_published_rows(["TX"], fresh, saved)
        self.assertEqual([church["name"] for church in merged], [church["name"] for church in saved])
        self.assertIn("fresh 10", stderr.getvalue())
        self.assertIn("kept 40", stderr.getvalue())

    def test_never_published_fresh_four_publishes_four(self):
        fresh = [
            _church(name=f"WY {i}", state="WY", city="Cheyenne", address1=f"{i} Capitol Ave", zip="82001")
            for i in range(1, 5)
        ]
        self.assertLess(len(fresh), refresh.MIN_PER_STATE)
        stderr = io.StringIO()
        with redirect_stderr(stderr):
            merged = refresh.keep_published_rows(["WY"], fresh, [])
        self.assertEqual([church["name"] for church in merged], [church["name"] for church in fresh])
        self.assertNotIn("kept 0", stderr.getvalue())
        self.assertEqual(refresh.HELD_STATES, [])

    def test_held_state_is_recorded(self):
        saved = self._published_texas(5)
        fresh = [
            _church(name=f"Fresh TX {i}", state="TX", city="Houston", address1=f"{i} Fresh Ave", zip="77002")
            for i in range(1, 4)
        ]
        refresh.keep_published_rows(["TX"], fresh, saved)
        self.assertEqual(refresh.HELD_STATES, [{"state": "TX", "saved": 5, "fresh": 3}])
        longer = [
            _church(name=f"Fresh TX {i}", state="TX", city="Houston", address1=f"{i} Fresh Ave", zip="77002")
            for i in range(1, 8)
        ]
        refresh.keep_published_rows(["TX"], longer, saved)
        self.assertEqual(refresh.HELD_STATES, [])

    def test_new_state_returning_zero_is_logged_and_does_not_fail(self):
        florida = [_church(name=f"FL {i}", address1=f"{i} Main Street") for i in range(1, 201)]
        self.assertGreaterEqual(len(florida), refresh.MIN_STATEWIDE)
        stderr = io.StringIO()
        with redirect_stderr(stderr):
            merged = refresh.keep_published_rows(["FL", "WY"], florida, florida)
            refresh.require_complete_download(["FL", "WY"], merged)
        self.assertEqual([church["state"] for church in merged], ["FL"] * len(florida))
        log = stderr.getvalue()
        self.assertIn("WY", log)
        self.assertIn("fresh 0", log)
        self.assertIn("kept 0", log)

    def test_short_download_fails_the_combined_floor(self):
        # Above the old per-state warning line, still under the combined floor of 100.
        florida = [
            _church(name=f"FL {i}", address1=f"{i} Main Street")
            for i in range(1, refresh.MIN_PER_STATE + 1)
        ]
        self.assertGreaterEqual(len(florida), refresh.MIN_PER_STATE)
        self.assertLess(len(florida), refresh.MIN_STATEWIDE)
        with self.assertRaises(SystemExit) as caught:
            refresh.require_complete_download(["FL"], florida)
        self.assertIn(f"Parsed only {len(florida)} churches", str(caught.exception))
        self.assertNotIn("each requested state", str(caught.exception))

    def test_empty_download_fails_the_combined_floor(self):
        with self.assertRaises(SystemExit) as caught:
            refresh.require_complete_download(["FL", "TX"], [])
        self.assertIn("Parsed only 0 churches", str(caught.exception))

    def test_states_at_the_combined_floor_are_accepted(self):
        florida = [_church(name=f"FL {i}", address1=f"{i} Main Street") for i in range(1, 101)]
        texas = [
            _church(name=f"TX {i}", state="TX", city="Houston", address1=f"{i} Texas Ave", zip="77002")
            for i in range(1, refresh.MIN_PER_STATE + 1)
        ]
        refresh.require_complete_download(["FL", "TX"], florida + texas)

    def test_main_does_not_write_a_short_download(self):
        # A never-published state keeps a non-empty short scrape. Ten churches
        # still miss the combined floor, so nothing is written.
        wyoming = [
            _church(name=f"WY {i}", state="WY", city="Cheyenne", address1=f"{i} Capitol Ave", zip="82001")
            for i in range(1, 11)
        ]

        def continued(*args, **kwargs):
            raise AssertionError("refresh continued after a short download")

        original_fetch = refresh.fetch_states
        original_geocode = refresh.geocode_addresses
        original_write = refresh.write_outputs
        refresh.fetch_states = lambda delay, states: list(wyoming)
        refresh.geocode_addresses = continued
        refresh.write_outputs = continued
        try:
            with self.assertRaises(SystemExit) as caught:
                refresh.main(["WY"])
        finally:
            refresh.fetch_states = original_fetch
            refresh.geocode_addresses = original_geocode
            refresh.write_outputs = original_write
        self.assertIn("Parsed only 10 churches", str(caught.exception))

    def test_main_writes_kept_rows_for_a_short_published_state(self):
        fresh_iowa = [
            _church(
                name=f"Fresh IA {i}",
                state="IA",
                city="Des Moines",
                address1=f"{i} Locust Street",
                zip="50309",
            )
            for i in range(1, 6)
        ]
        florida = [
            _church(name=f"FL {i}", address1=f"Oak Street", zip="")
            for i in range(1, 101)
        ]
        saved = refresh.load_existing(ROOT / "churches.json")
        saved_iowa = [church for church in saved if church["state"] == "IA"]
        self.assertGreaterEqual(len(saved_iowa), refresh.MIN_PER_STATE)
        written: list[list[dict]] = []

        original_fetch = refresh.fetch_states
        original_geocode = refresh.geocode_addresses
        original_fallback = refresh.fallback_geocode
        original_centroids = refresh.load_postal_centroids
        original_write = refresh.write_outputs
        refresh.fetch_states = lambda delay, states: list(florida) + list(fresh_iowa)
        refresh.geocode_addresses = lambda churches, allowed: {}
        refresh.fallback_geocode = lambda church, sleep=None: None
        refresh.load_postal_centroids = lambda needed: {}
        refresh.write_outputs = lambda json_path, js_path, churches: written.append(list(churches))
        try:
            refresh.main(["FL", "IA"])
        finally:
            refresh.fetch_states = original_fetch
            refresh.geocode_addresses = original_geocode
            refresh.fallback_geocode = original_fallback
            refresh.load_postal_centroids = original_centroids
            refresh.write_outputs = original_write
            if refresh.HELD_STATES_PATH.exists():
                refresh.HELD_STATES_PATH.unlink()
        self.assertEqual(len(written), 1)
        got = [church for church in written[0] if church["state"] == "IA"]
        self.assertEqual(got, saved_iowa)
        self.assertFalse(any(church["name"].startswith("Fresh IA") for church in written[0]))

    def test_fetch_states_single_state_does_not_sleep(self):
        sleeps: list[float] = []
        original = refresh.fetch_churches
        refresh.fetch_churches = lambda delay, state="FL": [_church(state=state)]
        try:
            refresh.fetch_states(3, ["FL"], sleep=sleeps.append)
        finally:
            refresh.fetch_churches = original
        self.assertEqual(sleeps, [])

    def test_resolve_locations_drops_out_of_state_saved_pin_and_centroid(self):
        church = _church(
            name="IDD Evangelio Completo Canton",
            address1="3301 Harmont Ave NE",
            city="Canton",
            state="IL",
            zip="44709",
        )
        bad_saved = refresh.make_record(church, 40.8229, -81.3826, False, "")
        self.assertFalse(refresh.saved_pin_valid(bad_saved))

        resolved = refresh.resolve_locations(
            [church],
            [bad_saved],
            {},
            {"44709": (40.85, -81.37)},
        )
        self.assertEqual(len(resolved), 1)
        self.assertIsNone(resolved[0]["lat"])
        self.assertIsNone(resolved[0]["lng"])
        self.assertFalse(resolved[0]["approx"])

    def test_resolve_locations_keeps_valid_in_state_saved_pin(self):
        church = _church(
            name="Springfield Church",
            address1="100 Main St",
            city="Springfield",
            state="IL",
            zip="62701",
        )
        good_saved = refresh.make_record(church, 39.8017, -89.6436, False, "Sangamon")
        self.assertTrue(refresh.saved_pin_valid(good_saved))

        resolved = refresh.resolve_locations([church], [good_saved], {}, {})
        self.assertEqual(resolved[0]["lat"], 39.8017)
        self.assertEqual(resolved[0]["lng"], -89.6436)

    def test_parse_locator_church_email_without_colon(self):
        rows = [
            ("Grace Church of God", "Grace Church of God"),
            ("123 Main St", None),
            ("Tampa, FL 33602", None),
            ("Church Email", None),
            ("Phone: 813-555-0100", None),
        ]
        church, next_index = refresh._parse_block("Grace Church of God", rows, 1)
        self.assertEqual(next_index, len(rows))
        self.assertIsNotNone(church)
        self.assertEqual(church["email"], "")
        self.assertEqual(church["address1"], "123 Main St")
        self.assertEqual(church["phone"], "813-555-0100")


if __name__ == "__main__":
    unittest.main()
