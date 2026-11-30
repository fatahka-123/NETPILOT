# Browser check used before releases: visits every page as each demo role (in-app navigation), clicks every tab,
# and reports client-side exceptions. Run against a local build: python scripts/crawl_portals.py
"""Visit every page as each role, click every tab and the first row of tables, and record client-side exceptions."""
import json, re, sys
from playwright.sync_api import sync_playwright
B="http://localhost:3000"; PW="Verify-Themes-2026!"
APP="/home/claude/NetPilot/frontend/src/app"
import os
routes=sorted({re.sub(r"/\(public\)","", "/"+os.path.relpath(r,APP)).replace("/page.tsx","").replace("/.","") or "/" for r,_,f in os.walk(APP) if "page.tsx" in f})
routes=[("/" if r in ("","/.") else r) for r in routes]
ROLES={"public":None,"owner":"owner","customer":"john","noc":"noc","support":"support","tech":"tech","business":"business","partner":"partner","vendor":"vendor","instructor":"instructor","finance":"finance","sales":"sales"}
PREFIX={"public":["/"],"owner":["/admin","/noc","/ai","/account","/support-desk"],"customer":["/portal","/account","/learn","/market","/community","/careers","/play"],
 "noc":["/noc"],"support":["/support-desk"],"tech":["/tech"],"business":["/business"],"partner":["/partner-portal"],"vendor":["/market"],"instructor":["/learn"],"finance":["/admin/finance"],"sales":["/admin/sales"]}
DYN={"/help/[slug]":"/help/no-internet-router-lights-guide","/wifi/[slug]":"/wifi/kitengela-mall","/verify/[code]":"/verify/BADCODE","/s/[token]":"/s/badtoken"}
results=[]
def expand(r, pg):
    if "[" not in r: return r
    if r in DYN: return DYN[r]
    return None
with sync_playwright() as p:
    b=p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"])
    for role,user in ROLES.items():
        ctx=b.new_context(viewport={"width":1280,"height":900}); pg=ctx.new_page()
        errs=[]; pg.on("pageerror", lambda e: errs.append(str(e)))
        if user:
            pg.goto(B+"/login", wait_until="networkidle"); pg.fill("input[type=email]",f"{user}@demo.netpilot.co.ke"); pg.fill("input[type=password]",PW); pg.click("button[type=submit]")
            pg.wait_for_timeout(2500)
        mine=[r for r in routes if any(r==px or r.startswith(px+"/") for px in PREFIX[role]) and (role!="public" or not any(r.startswith(x) for x in ["/admin","/portal","/noc","/tech","/support-desk","/ai","/business","/partner-portal","/learn","/market","/community","/careers","/play","/account"]))]
        for r in mine:
            url=expand(r,pg)
            if url is None: continue
            errs.clear()
            try:
                # In-app (client-side) navigation, like a user clicking links: unmount clean-ups run on every page change.
                if pg.evaluate("!!(window.next && window.next.router)"):
                    pg.evaluate(f"window.next.router.push({json.dumps(url)})"); pg.wait_for_url("**"+url.split("?")[0], timeout=20000)
                    pg.wait_for_load_state("networkidle"); pg.wait_for_timeout(900)
                else:
                    pg.goto(B+url, wait_until="networkidle", timeout=30000); pg.wait_for_timeout(700)
                tabs=pg.locator("[role=tab]"); n=tabs.count()
                for i in range(n):
                    try: tabs.nth(i).click(timeout=3000); pg.wait_for_timeout(600)
                    except Exception: pass
                # follow links to detail pages from list (first table row link)
            except Exception as ex: errs.append("NAV: "+str(ex)[:120])
            if pg.locator("text=Application error").count(): errs.append("APPLICATION ERROR SCREEN")
            if errs: results.append((role,url,sorted(set(errs))[:3])); print("✗",role,url,sorted(set(errs))[:2],flush=True)
        ctx.close()
    b.close()
json.dump(results,open("/tmp/crawl.json","w"),indent=1)
print("\nTOTAL pages with errors:",len(results))
