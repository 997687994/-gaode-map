# -*- coding: utf-8 -*-
import requests

q = ('[out:json][timeout:180];'
     'way["highway"]["name"~"工农路|泉州路|毓秀路|石羊路"](34.60,113.45,34.85,113.80);'
     'out count;')
for url in ("https://overpass-api.de/api/interpreter",
            "https://maps.mail.ru/osm/tools/overpass/api/interpreter"):
    try:
        r = requests.post(url, data={"data": q}, timeout=200,
                          headers={"User-Agent": "zz-school-map/1.2"})
        print(url, r.status_code, r.text[:400].replace("\n", " "))
    except Exception as exc:  # noqa: BLE001
        print(url, "ERR", type(exc).__name__, exc)
