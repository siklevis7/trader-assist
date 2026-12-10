"""Aggregates tracker results and writes a self-contained HTML dashboard (works offline)."""
from __future__ import annotations

import json
import math
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

from .scenarios import FORWARD_START, MIN_TRADES, SCENARIOS, classify, stats

CHANCE_RATE = 0.023   # share of no-edge tests expected to show t >= 2 by luck alone (one-sided)


def _curve(frames: list[pd.DataFrame], points: int = 240) -> list[list]:
    if not frames:
        return []
    df = pd.concat(frames, ignore_index=True)
    if df.empty:
        return []
    t = pd.to_datetime(df["time"])
    if t.dt.tz is not None:
        t = t.dt.tz_convert(None)
    df = pd.DataFrame({"t": t, "r": df["r"].astype(float)}).sort_values("t")
    cum = df["r"].cumsum().to_numpy()
    ts = df["t"].dt.strftime("%Y-%m-%d").to_numpy()
    idx = np.unique(np.linspace(0, len(df) - 1, min(points, len(df))).astype(int))
    return [[ts[i], round(float(cum[i]), 3)] for i in idx]


def _r(df: pd.DataFrame | None) -> np.ndarray:
    return np.array([]) if df is None or df.empty else df["r"].to_numpy(dtype=float)


def _round(st: dict) -> dict:
    return {k: (round(v, 4) if isinstance(v, float) and math.isfinite(v) else v) for k, v in st.items()}


MIN_WEEKS = 8


def pooled_stats(frames: list[pd.DataFrame]) -> dict:
    """Stats for trades pooled across markets, with a CORRELATION-SAFE t-score.

    Markets move together (crashes, rallies), so trades from different markets in the same week are
    not independent evidence. The t-score is computed on the series of weekly average results, so
    each week counts once however many markets traded in it.
    """
    if not frames:
        st = stats(np.array([]))
        st["weeks"] = 0
        return st
    df = pd.concat(frames, ignore_index=True)
    st = stats(df["r"].to_numpy(dtype=float))
    t = pd.to_datetime(df["time"])
    t = t.dt.tz_convert(None) if t.dt.tz is not None else t
    weekly = df.groupby(t.dt.to_period("W"))["r"].mean()
    m = len(weekly)
    st["t_trades"] = st["t"]
    sd = weekly.std(ddof=1) if m > 1 else 0.0
    st["t"] = float(weekly.mean() / sd * math.sqrt(m)) if m >= 3 and sd > 0 else 0.0
    st["weeks"] = int(m)
    st["status"] = "too_few" if (st["n"] < MIN_TRADES or m < MIN_WEEKS) else classify(st)
    return st


RECENT_YEARS = 10
RECENT_START = FORWARD_START - pd.DateOffset(years=RECENT_YEARS)


def _since(df: pd.DataFrame, start) -> pd.DataFrame:
    t = pd.to_datetime(df["time"])
    t = t.dt.tz_localize("UTC") if t.dt.tz is None else t.dt.tz_convert("UTC")
    return df[(t >= start).to_numpy()]


def recent_slice(baseline: dict, start=RECENT_START) -> dict:
    """Baseline trades from the last RECENT_YEARS years before the forward start only."""
    out = {}
    for s, res in baseline.items():
        keep = {k: _since(df, start) for k, df in res.items() if df is not None and not df.empty}
        keep = {k: df for k, df in keep.items() if not df.empty}
        if keep:
            out[s] = keep
    return out


def build(metas: dict, forward: dict, baseline: dict, run_info: dict) -> dict:
    """metas: {sym: SymbolMeta}; forward/baseline: {sym: {key: DataFrame(time, r)}}.

    Three periods: fwd (since FORWARD_START), rec (last RECENT_YEARS of history), base (all history).
    """
    recent = recent_slice(baseline)
    run_info = {**run_info, "rec_trades": sum(len(df) for res in recent.values() for df in res.values()),
                "recent_start": RECENT_START.strftime("%Y-%m-%d"), "recent_years": RECENT_YEARS}
    periods = (("fwd", "f", forward), ("rec", "r", recent), ("base", "b", baseline))
    families, combos = [], []
    for sc in SCENARIOS:
        key = sc["key"]
        fam = {**sc}
        for label, _, src in periods:
            frames = [res[key] for res in src.values() if key in res and not res[key].empty]
            fam[label] = _round(pooled_stats(frames))
            per_mkt = {s: stats(_r(res.get(key))) for s, res in src.items() if key in res}
            judged = [v for v in per_mkt.values() if v["n"] >= MIN_TRADES]
            fam[f"{label}_markets"] = len([v for v in per_mkt.values() if v["n"] > 0])
            fam[f"{label}_mkts_pos"] = len([v for v in judged if v["avg"] > 0])
            fam[f"{label}_mkts_judged"] = len(judged)
            by_cls: dict[str, list] = {}
            for s, res in src.items():
                if key in res and not res[key].empty and s in metas:
                    by_cls.setdefault(metas[s].cls, []).append(res[key])
            fam[f"{label}_classes"] = {c: _round(pooled_stats(v)) for c, v in sorted(by_cls.items())}
            fam[f"{label}_curve"] = _curve(frames)
        families.append(fam)

    syms = sorted(set(forward) | set(baseline))
    for s in syms:
        m = metas.get(s)
        for sc in SCENARIOS:
            key = sc["key"]
            row = {"s": s, "c": m.cls if m else "other", "k": key}
            for _, short, src in periods:
                v = stats(_r(src.get(s, {}).get(key)))
                row[short] = [v["n"], round(v["avg"], 4), round(min(v["pf"], 99), 2), round(v["t"], 2), v["status"]]
            if row["f"][0] == 0 and row["b"][0] == 0:
                continue
            combos.append(row)

    markets = [{"s": s, "m": metas[s].market, "c": metas[s].cls, "d": metas[s].description,
                "deep": s in baseline, "spread": round(metas[s].p75, 1)}
               for s in sorted(metas)]

    def chance(short):
        judged = [c for c in combos if c[short][0] >= MIN_TRADES]
        found = len([c for c in judged if c[short][4] == "holding_up"])
        return {"judged": len(judged), "found": found, "expected": round(len(judged) * CHANCE_RATE, 1)}

    return {"run": run_info, "families": families, "combos": combos, "markets": markets,
            "chance": {label: chance(short) for label, short, _ in periods},
            "scenario_count": len(SCENARIOS), "forward_start": FORWARD_START.strftime("%Y-%m-%d"),
            "min_trades": MIN_TRADES}


def write_html(report: dict, path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(report, separators=(",", ":"), default=str).replace("</", "<\\/")
    html = TEMPLATE.replace("/*__DATA__*/", payload)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(html, encoding="utf-8")
    tmp.replace(path)
    return path


def write_csv(report: dict, path: Path) -> Path:
    rows = []
    labels = {s["key"]: s["label"] for s in SCENARIOS}
    for c in report["combos"]:
        rows.append({"symbol": c["s"], "class": c["c"], "scenario": labels.get(c["k"], c["k"]),
                     "fwd_trades": c["f"][0], "fwd_avg": c["f"][1], "fwd_pf": c["f"][2], "fwd_t": c["f"][3],
                     "fwd_status": c["f"][4], "recent_trades": c["r"][0], "recent_avg": c["r"][1],
                     "recent_pf": c["r"][2], "recent_t": c["r"][3], "recent_status": c["r"][4],
                     "base_trades": c["b"][0], "base_avg": c["b"][1],
                     "base_pf": c["b"][2], "base_t": c["b"][3], "base_status": c["b"][4]})
    pd.DataFrame(rows).to_csv(path, index=False)
    return path


TEMPLATE = r"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Strategy Tracker</title>
<style>
:root{--bg:#f6f7f9;--panel:#fff;--ink:#16202c;--muted:#5d6b7a;--line:#dfe4ea;--accent:#1f6feb;
--good:#1b7f3b;--prom:#0f766e;--np:#6b7280;--bad:#b3261e;--few:#9aa5b1;--goodbg:#e6f4ea;--badbg:#fbeaea;--chip:#eef1f5}
@media (prefers-color-scheme:dark){:root:not([data-theme=light]){--bg:#0f141a;--panel:#161d26;--ink:#e6ebf1;--muted:#93a1b0;
--line:#263240;--accent:#58a6ff;--good:#3fb950;--prom:#2dd4bf;--np:#9ca3af;--bad:#f85149;--few:#5c6773;--goodbg:#12301c;--badbg:#3a1614;--chip:#1e2834}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:14px/1.45 "Segoe UI",system-ui,sans-serif}
header{padding:20px 24px 8px}h1{margin:0;font-size:22px}h2{font-size:16px;margin:0 0 10px}
.sub{color:var(--muted);margin-top:4px}.wrap{padding:0 24px 40px;max-width:1400px}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:12px;margin:14px 0}
.card{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:12px 14px}
.card .v{font-size:24px;font-weight:600}.card .l{color:var(--muted);font-size:12px}
.panel{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:16px;margin:14px 0}
.tabs{display:flex;gap:6px;flex-wrap:wrap;margin-top:12px}.tab{border:1px solid var(--line);background:var(--panel);color:var(--ink);
padding:7px 14px;border-radius:999px;cursor:pointer;font:inherit}.tab.on{background:var(--accent);color:#fff;border-color:var(--accent)}
.toggle{display:inline-flex;border:1px solid var(--line);border-radius:8px;overflow:hidden}.toggle button{border:0;background:var(--panel);color:var(--ink);padding:6px 12px;cursor:pointer;font:inherit}
.toggle button.on{background:var(--accent);color:#fff}
table{width:100%;border-collapse:collapse;font-size:13px}th,td{padding:7px 8px;border-bottom:1px solid var(--line);text-align:right;white-space:nowrap}
th{color:var(--muted);font-weight:600;cursor:pointer;position:sticky;top:0;background:var(--panel)}th:first-child,td:first-child,td.l,th.l{text-align:left;white-space:normal}
tr.row:hover{background:var(--chip);cursor:pointer}.scroll{max-height:560px;overflow:auto}
.st{display:inline-block;padding:2px 8px;border-radius:999px;font-size:12px;font-weight:600;color:#fff}
.holding_up{background:var(--good)}.promising{background:var(--prom)}.not_proven{background:var(--np)}.losing{background:var(--bad)}.too_few{background:var(--few)}
.pos{color:var(--good)}.neg{color:var(--bad)}.muted{color:var(--muted)}
.bar{display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin-bottom:10px}input,select{font:inherit;padding:6px 9px;border:1px solid var(--line);border-radius:7px;background:var(--panel);color:var(--ink)}
.warn{border-left:4px solid var(--bad);background:var(--badbg);padding:10px 12px;border-radius:6px;margin:10px 0}
.note{border-left:4px solid var(--accent);background:var(--chip);padding:10px 12px;border-radius:6px;margin:10px 0}
.grid2{display:grid;grid-template-columns:1fr 1fr;gap:14px}@media(max-width:900px){.grid2{grid-template-columns:1fr}}
svg text{fill:var(--muted);font-size:11px}.legend span{margin-right:10px}
</style></head><body>
<header><h1>Strategy Tracker</h1><div class="sub" id="sub"></div>
<div class="tabs" id="tabs"></div></header>
<div class="wrap"><div id="view"></div></div>
<script id="data" type="application/json">/*__DATA__*/</script>
<script>
const D=JSON.parse(document.getElementById('data').textContent);
const SC={};D.families.forEach(f=>SC[f.key]=f);
const STATUS={holding_up:'Holding up',promising:'Promising',not_proven:'Not proven',losing:'Losing',too_few:'Too few trades'};
let period='fwd',tab='overview',sel=null;
const PI={fwd:'f',rec:'r',base:'b'};
const esc=s=>String(s).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const st=s=>`<span class="st ${s}">${STATUS[s]}</span>`;
const pfx=v=>Number(v)>=99?'no losses':Number(v).toFixed(2);
const num=(v,u,d)=>{if(v===null||v===undefined)return'-';const x=Number(v);const t=(u==='bps'?x.toFixed(1)+' bps':x.toFixed(d??3)+(u==='R'?'R':''));return`<span class="${x>0?'pos':x<0?'neg':''}">${x>0?'+':''}${t}</span>`};
const PWORD={fwd:'forward',rec:'last '+D.run.recent_years+' years',base:'full history'};
function periodName(p){return p==='fwd'?`Forward (since ${D.forward_start})`:p==='rec'?`Last ${D.run.recent_years} years (${D.run.recent_start} to ${D.forward_start})`:`Full history (everything before ${D.forward_start})`}
function sub(){const r=D.run;document.getElementById('sub').innerHTML=
`Updated ${esc(r.updated)} · ${r.markets} markets tracked (${r.deep} with full history) · ${D.scenario_count} scenarios each · forward record started ${D.forward_start} (${r.forward_days} days ago)`+
(r.note?` · <b>${esc(r.note)}</b>`:'')+(r.source?`<br>Data: ${esc(r.source)}`:'')}
function tabs(){const T=[['overview','Overview'],['strategies','All strategies'],['combos','Market × strategy'],['markets','Markets'],['help','How to read this']];
document.getElementById('tabs').innerHTML=T.map(([k,l])=>`<button class="tab ${tab===k?'on':''}" onclick="tab='${k}';render()">${l}</button>`).join('')+
` <span class="toggle" style="margin-left:8px"><button class="${period==='fwd'?'on':''}" onclick="period='fwd';render()">Forward</button><button class="${period==='rec'?'on':''}" onclick="period='rec';render()">Last ${D.run.recent_years} years</button><button class="${period==='base'?'on':''}" onclick="period='base';render()">Full history</button></span>`}
function counts(list,get){const c={holding_up:0,promising:0,not_proven:0,losing:0,too_few:0};list.forEach(x=>c[get(x)]++);return c}
function overview(){
 const fams=D.families;const c=counts(fams,f=>f[period].status);const ch=D.chance[period];
 const judged=fams.filter(f=>f[period].n>=D.min_trades).sort((a,b)=>b[period].t-a[period].t);
 const best=judged.slice(0,8),worst=judged.slice(-8).reverse();
 let h=`<div class="cards">
 <div class="card"><div class="v">${D.run.markets}</div><div class="l">markets tracked</div></div>
 <div class="card"><div class="v">${(D.run.markets*D.scenario_count).toLocaleString()}</div><div class="l">market × strategy combinations</div></div>
 <div class="card"><div class="v">${D.run[period+'_trades'].toLocaleString()}</div><div class="l">${PWORD[period]} trades simulated</div></div>
 <div class="card"><div class="v pos">${c.holding_up}</div><div class="l">strategies holding up (all markets pooled)</div></div>
 <div class="card"><div class="v">${c.promising}</div><div class="l">promising</div></div>
 <div class="card"><div class="v neg">${c.losing}</div><div class="l">losing</div></div>
 <div class="card"><div class="v">${c.too_few}</div><div class="l">too few trades yet</div></div></div>`;
 if(!ch.judged)h+=`<div class="note"><b>Luck check:</b> no market × strategy combination has ${D.min_trades}+ trades in this period yet, so nothing can be judged.</div>`;else h+=`<div class="${ch.found>ch.expected*1.5&&ch.found>3?'note':'warn'}"><b>Luck check (${PWORD[period]}):</b> of ${ch.judged.toLocaleString()} market × strategy combinations with ${D.min_trades}+ trades, ${ch.found} show "Holding up". If none of them had any real edge, about <b>${ch.expected}</b> would look that good by pure chance. ${ch.found<=ch.expected*1.5?'So far that is <b>no more than luck would produce</b>.':'That is more than luck alone would produce, but check that the same ones hold up in both periods.'}</div>`;
 if(period==='fwd'&&D.run.forward_days<60)h+=`<div class="note">The forward record is only ${D.run.forward_days} days old. Pooled verdicts need ${D.min_trades}+ trades spread over at least 8 weeks, so expect "Too few trades" until about late January.</div>`;
 h+=`<div class="grid2"><div class="panel"><h2>Strongest so far — ${periodName(period)}</h2>${famTable(best,true)}</div><div class="panel"><h2>Weakest so far</h2>${famTable(worst,true)}</div></div>`;
 h+=`<div class="panel"><h2>Strategies that look good in BOTH periods</h2><div class="muted" style="margin-bottom:8px">The most trustworthy signal: positive on history and still positive on new data. Needs ${D.min_trades}+ trades in each.</div>`;
 const both=fams.filter(f=>f.fwd.n>=D.min_trades&&f.rec.n>=D.min_trades&&f.fwd.avg>0&&f.rec.avg>0&&f.rec.t>=1).sort((a,b)=>b.fwd.t-a.fwd.t);
 h+=both.length?famTable(both,false):'<div class="muted">None yet.</div>';h+='</div>';
 const hist=fams.filter(f=>f.base.n>=D.min_trades&&f.base.t>=1).sort((a,b)=>b.base.t-a.base.t);
 h+=`<div class="panel"><h2>Full history vs last ${D.run.recent_years} years</h2><div class="muted" style="margin-bottom:8px">Strategies that look at least promising on full history. Many published edges fade once they become well known: if the last ${D.run.recent_years} years are much weaker, the edge may already be gone.</div>`;
 h+=hist.length?`<div class="scroll"><table><tr><th class="l">Strategy</th><th>Full history avg</th><th>Full history t</th><th>Last ${D.run.recent_years}y trades</th><th>Last ${D.run.recent_years}y avg</th><th>Last ${D.run.recent_years}y t</th><th>Last ${D.run.recent_years}y verdict</th></tr>`+
  hist.map(f=>`<tr class="row" onclick="sel='${f.key}';tab='detail';render()"><td class="l">${esc(f.label)}</td><td>${num(f.base.avg,f.unit)}</td><td>${f.base.t.toFixed(2)}</td><td>${f.rec.n.toLocaleString()}</td><td>${num(f.rec.avg,f.unit)}</td><td>${f.rec.t.toFixed(2)}</td><td>${st(f.rec.status)}</td></tr>`).join('')+'</table></div>':'<div class="muted">None.</div>';
 h+='</div>';return h}
function famTable(list,short){
 return`<div class="scroll"><table><tr><th class="l">Strategy</th><th>Trades</th><th>Avg / trade</th><th>Profit factor</th><th>Win %</th><th>t-score</th><th>Verdict</th>${short?'':`<th>Last ${D.run.recent_years}y avg</th><th>Last ${D.run.recent_years}y t</th><th>Full history avg</th><th>Full history t</th>`}</tr>`+
 list.map(f=>{const s=f[period];return`<tr class="row" onclick="sel='${f.key}';tab='detail';render()"><td class="l">${esc(f.label)}</td><td>${s.n.toLocaleString()}</td><td>${num(s.avg,f.unit)}</td><td>${pfx(s.pf)}</td><td>${s.win.toFixed(0)}%</td><td>${s.t.toFixed(2)}</td><td>${st(s.status)}</td>${short?'':`<td>${num(f.rec.avg,f.unit)}</td><td>${f.rec.t.toFixed(2)}</td><td>${num(f.base.avg,f.unit)}</td><td>${f.base.t.toFixed(2)}</td>`}</tr>`}).join('')+'</table></div>'}
let sortKey='t',sortDir=-1,famFilter='all';
function strategies(){
 let list=D.families.filter(f=>famFilter==='all'||f.family===famFilter);
 list.sort((a,b)=>{const ja=a[period].n>=D.min_trades,jb=b[period].n>=D.min_trades;if(sortKey!=='label'&&ja!==jb)return ja?-1:1;
  const va=sortKey==='label'?a.label:a[period][sortKey],vb=sortKey==='label'?b.label:b[period][sortKey];return(va>vb?1:va<vb?-1:0)*sortDir});
 return`<div class="panel"><div class="bar"><b>${periodName(period)}</b> · all markets pooled ·
 <select onchange="famFilter=this.value;render()">${[['all','All families'],['intraday','Intraday'],['swing','Swing'],['effect','Published effects']].map(([k,l])=>`<option value="${k}" ${famFilter===k?'selected':''}>${l}</option>`).join('')}</select>
 <span class="muted">Click a column to sort, a row for details.</span></div>
 <div class="scroll" style="max-height:none"><table><tr>${[['label','Strategy'],['n','Trades'],['avg','Avg / trade'],['pf','Profit factor'],['win','Win %'],['t','t-score'],['worst_streak','Worst losing run']].map(([k,l])=>`<th class="${k==='label'?'l':''}" onclick="sortDir=(sortKey==='${k}')?-sortDir:-1;sortKey='${k}';render()">${l}${sortKey===k?(sortDir<0?' ▼':' ▲'):''}</th>`).join('')}<th>Markets positive</th><th>Verdict</th></tr>`+
 list.map(f=>{const s=f[period];return`<tr class="row" onclick="sel='${f.key}';tab='detail';render()"><td class="l">${esc(f.label)}</td><td>${s.n.toLocaleString()}</td><td>${num(s.avg,f.unit)}</td><td>${pfx(s.pf)}</td><td>${s.win.toFixed(0)}%</td><td>${s.t.toFixed(2)}</td><td>${s.worst_streak}</td><td>${f[period+'_mkts_pos']} / ${f[period+'_mkts_judged']}</td><td>${st(s.status)}</td></tr>`}).join('')+'</table></div></div>'}
function chart(curves){
 const W=640,H=220,P=36;const all=curves.flatMap(c=>c.pts);if(!all.length)return'<div class="muted">No trades yet.</div>';
 const ys=all.map(p=>p[1]);let y0=Math.min(0,...ys),y1=Math.max(0,...ys);if(y0===y1){y1+=1}
 const X=(i,n)=>P+(W-P-10)*(n<=1?0:i/(n-1)),Y=v=>H-24-(H-34)*(v-y0)/(y1-y0);
 let s=`<svg viewBox="0 0 ${W} ${H}" width="100%"><line x1="${P}" x2="${W-10}" y1="${Y(0)}" y2="${Y(0)}" stroke="var(--line)"/>`;
 s+=`<text x="2" y="${Y(y1)+4}">${y1.toFixed(1)}</text><text x="2" y="${Y(y0)+4}">${y0.toFixed(1)}</text>`;
 curves.forEach(c=>{const n=c.pts.length;s+=`<polyline fill="none" stroke="${c.color}" stroke-width="2" points="${c.pts.map((p,i)=>X(i,n)+','+Y(p[1])).join(' ')}"/>`;
  if(n){s+=`<text x="${P}" y="${H-6}">${c.pts[0][0]}</text><text x="${W-80}" y="${H-6}">${c.pts[n-1][0]}</text>`}});
 return s+'</svg>'}
function detail(){
 const f=SC[sel];if(!f)return'';const u=f.unit;
 const row=(lab,s)=>`<tr><td class="l">${lab}</td><td>${s.n.toLocaleString()}</td><td>${num(s.avg,u)}</td><td>${pfx(s.pf)}</td><td>${s.win.toFixed(0)}%</td><td>${s.t.toFixed(2)}</td><td>${s.worst_streak}</td><td>${st(s.status)}</td></tr>`;
 let h=`<div class="panel"><button class="tab" onclick="tab='strategies';render()">← All strategies</button><h2 style="margin-top:12px">${esc(f.label)}</h2>
 <div class="muted">Units: ${u==='R'?'R = multiples of the amount risked per trade':'basis points (0.01%) of price per trade'}; all spreads, slippage and overnight fees included.</div>
 <table style="margin-top:10px"><tr><th class="l">Period</th><th>Trades</th><th>Avg / trade</th><th>Profit factor</th><th>Win %</th><th>t-score</th><th>Worst losing run</th><th>Verdict</th></tr>${row(periodName('fwd'),f.fwd)}${row(periodName('rec'),f.rec)}${row(periodName('base'),f.base)}</table></div>`;
 h+=`<div class="grid2"><div class="panel"><h2>Forward running total (all markets)</h2>${chart([{pts:f.fwd_curve,color:'var(--accent)'}])}</div><div class="panel"><h2>History running total (all markets)</h2>${chart([{pts:f.base_curve,color:'var(--muted)'}])}<div class="muted">The last ${D.run.recent_years} years start at ${D.run.recent_start}: compare the slope after that date with before.</div></div></div>`;
 const cls=[...new Set([...Object.keys(f.fwd_classes),...Object.keys(f.rec_classes),...Object.keys(f.base_classes)])];
 h+=`<div class="panel"><h2>By asset class</h2><table><tr><th class="l">Class</th><th>Fwd trades</th><th>Fwd avg</th><th>Fwd verdict</th><th>${D.run.recent_years}y trades</th><th>${D.run.recent_years}y avg</th><th>${D.run.recent_years}y verdict</th><th>All trades</th><th>All avg</th><th>All verdict</th></tr>`+
 cls.map(c=>{const z={n:0,avg:0,status:'too_few'},a=f.fwd_classes[c]||z,m=f.rec_classes[c]||z,b=f.base_classes[c]||z;return`<tr><td class="l">${c}</td><td>${a.n}</td><td>${num(a.avg,u)}</td><td>${st(a.status)}</td><td>${m.n}</td><td>${num(m.avg,u)}</td><td>${st(m.status)}</td><td>${b.n}</td><td>${num(b.avg,u)}</td><td>${st(b.status)}</td></tr>`}).join('')+'</table></div>';
 const rows=D.combos.filter(c=>c.k===sel);const pi=PI[period];
 rows.sort((a,b)=>b[pi][3]-a[pi][3]);
 h+=`<div class="panel"><h2>Every market — ${periodName(period)}</h2><div class="scroll">${comboTable(rows,u,false)}</div></div>`;return h}
function comboTable(rows,unit,showStrat){
 return`<table><tr><th class="l">Market</th>${showStrat?'<th class="l">Strategy</th>':''}<th>Class</th><th>Fwd trades</th><th>Fwd avg</th><th>Fwd t</th><th>Fwd verdict</th><th>${D.run.recent_years}y trades</th><th>${D.run.recent_years}y avg</th><th>${D.run.recent_years}y t</th><th>${D.run.recent_years}y verdict</th><th>All trades</th><th>All avg</th><th>All t</th><th>All verdict</th></tr>`+
 rows.slice(0,400).map(c=>{const u=unit||SC[c.k].unit;return`<tr><td class="l">${esc(c.s)}</td>${showStrat?`<td class="l">${esc(SC[c.k].label)}</td>`:''}<td>${c.c}</td><td>${c.f[0]}</td><td>${num(c.f[1],u)}</td><td>${c.f[3].toFixed(2)}</td><td>${st(c.f[4])}</td><td>${c.r[0]}</td><td>${num(c.r[1],u)}</td><td>${c.r[3].toFixed(2)}</td><td>${st(c.r[4])}</td><td>${c.b[0]}</td><td>${num(c.b[1],u)}</td><td>${c.b[3].toFixed(2)}</td><td>${st(c.b[4])}</td></tr>`}).join('')+
 (rows.length>400?`<tr><td class="l muted" colspan="15">…and ${rows.length-400} more (see tracker_results.csv)</td></tr>`:'')+'</table>'}
let comboStatus='holding_up',comboClass='all';
function combos(){
 const pi=PI[period];const classes=[...new Set(D.combos.map(c=>c.c))].sort();
 let rows=D.combos.filter(c=>(comboStatus==='all'||c[pi][4]===comboStatus)&&(comboClass==='all'||c.c===comboClass));
 rows.sort((a,b)=>b[pi][3]-a[pi][3]);const ch=D.chance[period];
 return`<div class="panel"><div class="bar"><b>${periodName(period)}</b>
 <select onchange="comboStatus=this.value;render()">${[['all','All verdicts'],...Object.entries(STATUS)].map(([k,l])=>`<option value="${k}" ${comboStatus===k?'selected':''}>${l}</option>`).join('')}</select>
 <select onchange="comboClass=this.value;render()"><option value="all">All classes</option>${classes.map(c=>`<option ${comboClass===c?'selected':''}>${c}</option>`).join('')}</select>
 <span class="muted">${rows.length.toLocaleString()} combinations</span></div>
 <div class="warn">Single market × strategy results are the least reliable view: with ${ch.judged.toLocaleString()} combinations judged, about ${ch.expected} will look like "Holding up" by luck. Trust a result only if it holds up in <b>both</b> periods.</div>
 <div class="scroll">${comboTable(rows,null,true)}</div></div>`}
let mq='';
function markets(){
 const list=D.markets.filter(m=>!mq||(m.s+' '+m.d+' '+m.c).toLowerCase().includes(mq.toLowerCase()));
 let h=`<div class="panel"><div class="bar"><input id="mq" placeholder="Search a market, e.g. XAUUSD, gold, stocks" value="${esc(mq)}" oninput="mq=this.value;render()" style="min-width:320px"><span class="muted">${list.length} markets</span></div>`;
 if(list.length===1||(mq&&list.length<=3)){list.forEach(m=>{const rows=D.combos.filter(c=>c.s===m.s);const pi=PI[period];rows.sort((a,b)=>b[pi][3]-a[pi][3]);
  h+=`<h2 style="margin-top:14px">${esc(m.s)} <span class="muted">— ${esc(m.d)} (${m.c})</span></h2>${m.deep?'':'<div class="note">Full history not loaded yet — history will fill in on later runs.</div>'}<div class="scroll">${comboTable(rows,null,true)}</div>`})}
 else h+=`<div class="scroll"><table><tr><th class="l">Market</th><th class="l">Description</th><th>Class</th><th>Typical spread (pts)</th><th>Full history</th></tr>`+list.map(m=>`<tr class="row" onclick="mq='${esc(m.s)}';render()"><td class="l">${esc(m.s)}</td><td class="l">${esc(m.d)}</td><td>${m.c}</td><td>${m.spread}</td><td>${m.deep?'yes':'<span class="muted">pending</span>'}</td></tr>`).join('')+'</table></div>';
 return h+'</div>'}
function help(){return`<div class="panel"><h2>How to read this</h2>
<p><b>Forward</b> = trades signalled since ${D.forward_start}, the day the strategy rules were frozen. Those prices did not exist when the rules were written, so this is genuine new evidence — it grows every time the tracker runs. <b>Full history</b> = the same rules on all history before that date. <b>Last ${D.run.recent_years} years</b> = only the part of that history since ${D.run.recent_start}. Markets in 1990 or 2005 behaved differently from today (higher costs, less automated trading, fewer people exploiting the same patterns), so an edge that shows up only in old data is unlikely to still work.</p>
<p><b>Avg / trade</b>: in R (multiples of the amount risked) for strategies with a stop-loss, or basis points (0.01% of price) for the fixed-window effects. Spreads (the wider end of recent HFM spreads), extra slippage and HFM overnight fees are all included.</p>
<p><b>t-score</b>: how far the average is from zero relative to its noise. Around 2 or more means unlikely to be luck <i>for a single test</i>. For strategies pooled across markets it is measured on <b>weekly averages</b> (each week counts once), because markets move together and trades in the same week are not independent evidence; pooled verdicts also need ${8} weeks of trades. <b>Profit factor</b>: gross wins ÷ gross losses (above 1 = profitable).</p>
<p><b>Verdicts</b>: ${st('too_few')} fewer than ${D.min_trades} trades — ignore for now. ${st('losing')} average ≤ 0. ${st('not_proven')} positive but t below 1 (indistinguishable from luck). ${st('promising')} t between 1 and 2. ${st('holding_up')} t of 2 or more.</p>
<p><b>Why so cautious?</b> This tracker runs ${D.scenario_count} strategies on ${D.run.markets} markets — thousands of tests. By chance alone, roughly 2–3% of tests with no real edge will look "Holding up". The Luck check on the Overview compares what we found with what luck would produce. A strategy is only worth taking seriously if it holds up across many markets <i>and</i> in both periods.</p>
${D.run.costs?`<p><b>Cost model</b> (public data has no broker spreads, so these typical retail CFD costs are charged; plus slippage of 25% of the spread on each side):</p><table style="max-width:620px"><tr><th class="l">Asset class</th><th>Spread per round trip</th><th>Overnight fee, buys</th><th>Overnight fee, sells</th></tr>${Object.entries(D.run.costs).map(([k,v])=>`<tr><td class="l">${k}</td><td>${v.spread_pct.toFixed(3)}% of price</td><td>${v.long_pct_yr.toFixed(1)}% / year</td><td>${v.short_pct_yr.toFixed(1)}% / year</td></tr>`).join('')}</table><p class="muted">Futures prices already include carry, so no overnight fee is charged on them; continuous futures data can jump at contract rolls, which may create false signals on those markets.</p>`:''}
<p><b>Selection bias warning:</b> the stock list is today's largest US companies and the crypto list is coins that survived and grew. Choosing markets with hindsight flatters any strategy that buys rising markets (trend-following, momentum, turn-of-month), so treat gains concentrated in stocks or crypto with extra suspicion. Forex, indices, ETFs and futures are much less affected.</p>
<p>Runs rebuild everything from saved price history, so you never need to keep the tracker open. Results are also saved to <code>tracker_results.csv</code> next to this page. Not financial advice.</p></div>`}
function render(){sub();tabs();const v={overview,strategies,combos,markets,help,detail}[tab]();document.getElementById('view').innerHTML=v;
 const q=document.getElementById('mq');if(q&&tab==='markets'&&mq){q.focus();q.setSelectionRange(mq.length,mq.length)}}
render();
</script></body></html>"""
