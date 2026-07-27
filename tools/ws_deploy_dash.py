#!/usr/bin/env python3
"""Deploy a dashboard yaml to a storage-mode Lovelace dashboard via the WS API.

Usage: HA_WS_URL=wss://ha.example:8123/api/websocket ws_deploy_dash.py <token> <yaml_path> <url_path>
Backs up the current config to scratch/ before saving.
"""
import asyncio, json, os, pathlib, sys, aiohttp, yaml

TOKEN, YAML_PATH, URLPATH = sys.argv[1], sys.argv[2], sys.argv[3]
WS = os.environ.get("HA_WS_URL") or sys.exit("set HA_WS_URL (wss://<host>:8123/api/websocket)")
SCRATCH = pathlib.Path(__file__).resolve().parent.parent / "scratch"
SCRATCH.mkdir(exist_ok=True)
BACKUP = SCRATCH / f"dash-backup-{URLPATH}.json"


async def call(ws, i, p):
    await ws.send_json({"id": i, **p})
    while True:
        r = await ws.receive_json()
        if r.get("id") == i:
            return r


async def main():
    cfg = yaml.safe_load(open(YAML_PATH))
    assert "views" in cfg, "yaml must contain views"
    async with aiohttp.ClientSession() as s:
        async with s.ws_connect(WS, ssl=False, max_msg_size=0) as ws:
            await ws.receive_json()
            await ws.send_json({"type": "auth", "access_token": TOKEN})
            if (await ws.receive_json()).get("type") != "auth_ok":
                print("AUTH FAILED"); return 1
            # backup current
            r = await call(ws, 1, {"type": "lovelace/config", "url_path": URLPATH})
            cur = r.get("result")
            if cur:
                json.dump(cur, open(BACKUP, "w"), indent=1)
                print(f"backed up current -> {BACKUP}")
            r = await call(ws, 2, {"type": "lovelace/config/save",
                                   "url_path": URLPATH, "config": cfg})
            print("save success:", r.get("success"), (r.get("error") or {}).get("message", ""))
            # verify round-trip
            r = await call(ws, 3, {"type": "lovelace/config", "url_path": URLPATH})
            blob = json.dumps(r.get("result", {}))
            print("verify: pge_eva2 refs =", blob.count("pge_eva2"),
                  "| moyoung_rate_cents refs =", blob.count("moyoung_rate_cents"),
                  "| views =", [v.get("title") for v in r.get("result", {}).get("views", [])])


asyncio.run(main())
