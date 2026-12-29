"""Load GIS records into PostgreSQL + PostGIS (python main.py --stage gis --load-db).

The connection comes from DATABASE_URL in .env, e.g.
postgresql://postgres:<password>@localhost:5432/sale_deeds. It is never printed.
A missing database is created. Loading again updates the same deeds (deed_id)
and keeps any geometry already joined to them.
Two tables: sale_deeds (one row per deed) and conflicts (one row per conflicting value).
"""
import json
import os

from dotenv import load_dotenv

from deed_processing.config import ENV_FILE

SCHEMA = """
CREATE EXTENSION IF NOT EXISTS postgis;   -- for the geom column; adds its own table spatial_ref_sys

-- Earlier layout (deeds, parties, parcels) is replaced by the two tables below.
DROP TABLE IF EXISTS parcels, parties, deeds;

-- Table 1: one row per sale deed, all output fields.
CREATE TABLE IF NOT EXISTS sale_deeds (
    deed_id                     text PRIMARY KEY,   -- first stamp certificate, else "<pdf>#<n>"
    source_document             text,
    deed_number                 int,
    start_page                  int,
    end_page                    int,
    seller_name                 text[],
    seller_represented_by       text[],             -- same order as seller_name
    buyer_name                  text[],
    buyer_represented_by        text[],
    bigha                       numeric,
    biswa                       numeric,
    khasra_number               text[],
    selling_price               bigint,
    sale_deed_date              date,
    circle_rate_amount_per_area numeric,
    circle_rate_unit            text,               -- as printed in the deed
    circle_rate_amount          bigint,
    consideration_amount        bigint,
    buyer_address               text,
    village                     text,
    property_address            text,
    intended_land_use           text,
    state                       text,
    tehsil                      text,
    area_sqm                    numeric,
    registration_numbers        text[],
    stamp_certificates          text[],
    parcels                     jsonb,              -- each khasra split out, for the map join
    review_status               text,               -- ok / needs_review
    conflict_count              int,
    doubts                      text[],
    geom                        geometry(MultiPolygon, 4326),   -- empty until a khasra map is joined
    loaded_at                   timestamptz DEFAULT now()
);
CREATE INDEX IF NOT EXISTS sale_deeds_source ON sale_deeds (source_document, deed_number);
CREATE INDEX IF NOT EXISTS sale_deeds_village ON sale_deeds (village);
CREATE INDEX IF NOT EXISTS sale_deeds_geom ON sale_deeds USING gist (geom);

-- Table 2: one row per conflicting value (from conflicts.json).
CREATE TABLE IF NOT EXISTS conflicts (
    id              serial PRIMARY KEY,
    deed_id         text REFERENCES sale_deeds ON DELETE CASCADE,
    source_document text,
    deed_number     int,
    field           text,
    value           text,
    page            int,
    used_value      text,
    reason          text,
    found_by        text                -- model / python
);
CREATE INDEX IF NOT EXISTS conflicts_deed ON conflicts (deed_id);
"""

COLUMNS = ["deed_id", "source_document", "deed_number", "start_page", "end_page", "seller_name",
           "seller_represented_by", "buyer_name", "buyer_represented_by", "bigha", "biswa", "khasra_number",
           "selling_price", "sale_deed_date", "circle_rate_amount_per_area", "circle_rate_unit",
           "circle_rate_amount", "consideration_amount", "buyer_address", "village", "property_address",
           "intended_land_use", "state", "tehsil", "area_sqm", "registration_numbers", "stamp_certificates",
           "parcels", "review_status", "conflict_count", "doubts"]


def deed_row(d):
    """One sale_deeds row (in COLUMNS order) from a GIS record."""
    loc, area, money = d["location"], d["area_sold"], d["money"]
    people = {role: [p for p in d["parties"] if p["role"] == role] for role in ("seller", "buyer")}
    khasras = list(dict.fromkeys(p["as_printed"] for p in d["parcels"]))
    return [d["deed_id"], d["source_document"], d["deed_number"], d["pages"]["start"], d["pages"]["end"],
            [p["name"] for p in people["seller"]], [p["represented_by"] for p in people["seller"]],
            [p["name"] for p in people["buyer"]], [p["represented_by"] for p in people["buyer"]],
            area["bigha"], area["biswa"], khasras, money["selling_price_inr"], d["deed_date"],
            money["circle_rate_inr"], money["circle_rate_unit_as_printed"], money["circle_value_inr"],
            money["consideration_inr"], d["buyer_address"], loc["village"], loc["property_address"],
            d["land_use"], loc["state"], loc["tehsil"], area["area_sqm"], d["registration_numbers"],
            d["stamp_certificates"], json.dumps(d["parcels"], ensure_ascii=False), d["review"]["status"],
            d["review"]["conflicts"], [str(x) for x in d["review"]["doubts"]]]


def conflict_rows(d, report):
    """conflicts rows for one deed: one per conflicting value, from conflicts.json."""
    entry = (report or {}).get("deeds", {}).get(d["label"]) or {}
    return [[d["deed_id"], d["source_document"], d["deed_number"], c.get("item"), v.get("value"),
             v.get("page"), None if c.get("used_value") is None else str(c.get("used_value")),
             c.get("reason"), c.get("found_by")]
            for c in entry.get("conflicts") or [] for v in c.get("values") or []]


def connect():
    import psycopg
    from psycopg import sql
    from psycopg.conninfo import conninfo_to_dict, make_conninfo
    load_dotenv(ENV_FILE)
    url = os.getenv("DATABASE_URL")
    if not url:
        raise SystemExit("Add DATABASE_URL=postgresql://<user>:<password>@localhost:5432/sale_deeds to .env.")
    try:
        return psycopg.connect(url)
    except psycopg.OperationalError as error:
        name = conninfo_to_dict(url).get("dbname")
        if not name or "does not exist" not in str(error):
            raise SystemExit("Cannot connect to PostgreSQL with DATABASE_URL: check the server, "
                             "user and password.") from None
    with psycopg.connect(make_conninfo(url, dbname="postgres"), autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    print(f"Created database {name}")
    return psycopg.connect(url)


def load(gis, report=None):
    """Write the deeds of one PDF into sale_deeds and their conflicts into conflicts.
    Loading the same PDF again replaces its rows (a joined geom is kept)."""
    names = ", ".join(COLUMNS)
    marks = ", ".join(["%s"] * len(COLUMNS))
    updates = ", ".join(f"{c} = EXCLUDED.{c}" for c in COLUMNS[1:])
    ids = [d["deed_id"] for d in gis["deeds"]]
    with connect() as db:
        db.execute(SCHEMA)
        # Deeds of this PDF from an earlier run that no longer exist (e.g. boundaries changed).
        db.execute("DELETE FROM sale_deeds WHERE source_document = %s AND NOT (deed_id = ANY(%s))",
                   (gis["source_document"], ids))
        db.execute("DELETE FROM conflicts WHERE deed_id = ANY(%s)", (ids,))
        for d in gis["deeds"]:
            db.execute(f"INSERT INTO sale_deeds ({names}) VALUES ({marks}) "
                       f"ON CONFLICT (deed_id) DO UPDATE SET {updates}, loaded_at = now()", deed_row(d))
            for row in conflict_rows(d, report):
                db.execute("INSERT INTO conflicts (deed_id, source_document, deed_number, field, value, page, "
                           "used_value, reason, found_by) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)", row)
    return len(gis["deeds"])
