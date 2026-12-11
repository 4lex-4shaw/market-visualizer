"""S&P 500 universe: tickers, GICS sector / industry group (Wikipedia), shares (sp500-forward-fcf-multiple caps.csv latest)."""
import pandas as pd, io, json, pathlib
R = pathlib.Path(__file__).resolve().parents[1]
t = pd.read_html(io.StringIO((R/"data/raw/wiki_sp500.html").read_text()))[0]
g = pd.read_html(io.StringIO((R/"data/raw/wiki_gics.html").read_text()))[0]
g.columns = ["sec_code","sector","ig_code","industry_group","ind_code","industry","sub_code","sub_industry"]
g = g.drop_duplicates("sub_industry")
def norm(s): return str(s).strip().lower().replace("&","and").replace("  "," ")
sub2ig = {norm(s): (ig, int(c)) for s, ig, c in zip(g.sub_industry, g.industry_group, g.ig_code)}
rows = []; miss = []
for _, r in t.iterrows():
    k = norm(r["GICS Sub-Industry"])
    ig = sub2ig.get(k)
    if ig is None:
        # fall back: match by prefix
        cand = [v for kk, v in sub2ig.items() if kk.startswith(k[:12])]
        ig = cand[0] if cand else None
    if ig is None: miss.append((r.Symbol, r["GICS Sub-Industry"])); continue
    rows.append(dict(ticker=r.Symbol, name=r.Security, sector=r["GICS Sector"], sub_industry=r["GICS Sub-Industry"], industry_group=ig[0], ig_code=ig[1], cik=int(r.CIK)))
u = pd.DataFrame(rows)
c = pd.read_csv("/workspace/sp500-forward-fcf-multiple/data/derived/caps.csv")
c = c[c.date == "latest"]
sh = {}
for _, r in c.iterrows():
    sh[str(r.symbol)] = r.shares
    sh[str(r.company).split("_")[0]] = sh.get(str(r.company).split("_")[0], r.shares)
cap_cik = c.groupby(c.company.str.split("_").str[0]).market_cap.first()
u["shares"] = [sh.get(x, sh.get(x.replace(".", "-"), sh.get(x.replace(".", "")))) for x in u.ticker]
u["latest_cap_fcfrepo"] = [cap_cik.get(x, cap_cik.get(x.replace(".", ""), None)) for x in u.ticker]
u.to_csv(R/"data/universe.csv", index=False)
print(len(u), "unmatched GICS:", miss, "no shares:", u[u.shares.isna()].ticker.tolist(), "groups:", u.industry_group.nunique())
