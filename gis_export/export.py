"""Write gis_output.json and gis_output.geojson for one OpenAI result folder; optionally load the database."""
import json

from deed_processing.pages import save

from .normalize import build, geojson


def run(folder, load_db=False):
    final_path = folder / "final_output.json"
    if not final_path.is_file():
        raise SystemExit(f"No final_output.json in {folder}. Use an openai_only result folder.")
    gis = build(json.loads(final_path.read_text(encoding="utf-8")))
    save(folder / "gis_output.json", gis)
    save(folder / "gis_output.geojson", geojson(gis))
    print(f"Saved {folder / 'gis_output.json'} and gis_output.geojson ({gis['total_deeds']} deeds)")
    for d in gis["deeds"]:
        loc = d["location"]
        print(f"  {d['deed_id']}: {loc['village']} ({loc['tehsil'] or '-'}, {loc['state'] or '-'}) | "
              f"{len(d['parcels'])} parcel(s) | {d['area_sold']['area_sqm'] or '-'} sq m | {d['review']['status']}")
    if load_db:
        from .database import load
        conflicts_path = folder / "conflicts.json"
        report = json.loads(conflicts_path.read_text(encoding="utf-8")) if conflicts_path.is_file() else None
        print(f"Loaded {load(gis, report)} deeds into PostgreSQL (tables sale_deeds, conflicts).")
    return gis
