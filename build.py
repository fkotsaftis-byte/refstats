#!/usr/bin/env python3
"""refstats.gr static site generator.

Reads the four published Google Sheet CSVs (see config.json) and writes a
static site to ./public. Standard library only.

  python build.py                 # fetch CSVs from config.json, build ./public
  python build.py --local DIR     # read agones.csv, var.csv, omades.csv, diaitites.csv from DIR
  python build.py --preview       # links end in index.html (for previewing files without a server)
"""
import csv, io, json, os, re, shutil, sys, unicodedata, urllib.request
from collections import defaultdict
from datetime import datetime, timezone, timedelta
from html import escape

ROOT = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(ROOT, "public")
CFG = json.load(open(os.path.join(ROOT, "config.json"), encoding="utf-8"))
PREVIEW = "--preview" in sys.argv
LOCAL = sys.argv[sys.argv.index("--local") + 1] if "--local" in sys.argv else None
SITE = CFG["site_url"].rstrip("/")

# ---------------------------------------------------------------- data in
SEEN = {}  # every sheet read in this build, to tell when the data really changed
def fetch(name):
    if LOCAL:
        text = open(os.path.join(LOCAL, name + ".csv"), encoding="utf-8").read()
    else:
        req = urllib.request.Request(CFG["csv"][name], headers={"User-Agent": "refstats-build"})
        with urllib.request.urlopen(req, timeout=60) as r:
            text = r.read().decode("utf-8")
    SEEN[name] = text
    return text

def rows(name):
    data = list(csv.DictReader(io.StringIO(fetch(name))))
    return [{(k or "").strip(): (v or "").strip() for k, v in d.items()} for d in data]

def fetch_opt(name):
    """Sheets added later (τηλεκριτική). Missing link/file = feature off."""
    try:
        if LOCAL:
            f = os.path.join(LOCAL, name + ".csv")
            return open(f, encoding="utf-8").read() if os.path.exists(f) else ""
        return fetch(name) if CFG["csv"].get(name) else ""
    except Exception as e:
        print(f"Προειδοποίηση: δεν διαβάστηκε το φύλλο {name}: {e}")
        return ""

_TK = None
def rows_opt(name):
    """Returns the τηλεκριτική sheet `name`, recognised by its column headers,
    so it does not matter which link was put under which key in config.json."""
    global _TK
    if _TK is None:
        _TK = {}
        for k in ("sxoliastes", "faseis", "gnomes", "anakoinoseis"):
            text = fetch_opt(k)
            if not text.strip():
                continue
            hdr = {h.strip() for h in next(csv.reader(io.StringIO(text)))}
            kind = "anakoinoseis" if "Περίληψη" in hdr else "gnomes" if "Ετυμηγορία" in hdr else "faseis" if "Κατηγορία" in hdr else "sxoliastes" if "Ιδιότητα" in hdr else k
            data = list(csv.DictReader(io.StringIO(text)))
            _TK[kind] = [{(a or "").strip(): (b or "").strip() for a, b in d.items()} for d in data]
    return _TK.get(name, [])

def num(x):
    x = (x or "").strip().replace(",", ".")
    if not x:
        return 0
    try:
        return int(round(float(x)))
    except ValueError:
        return 0

def pdate(x):
    for f in ("%d/%m/%Y", "%Y-%m-%d", "%d/%m/%y", "%d.%m.%Y"):
        try:
            return datetime.strptime(x.strip(), f)
        except ValueError:
            pass
    return None

GR = str.maketrans({"α":"a","β":"v","γ":"g","δ":"d","ε":"e","ζ":"z","η":"i","θ":"th","ι":"i","κ":"k","λ":"l","μ":"m",
    "ν":"n","ξ":"x","ο":"o","π":"p","ρ":"r","σ":"s","ς":"s","τ":"t","υ":"y","φ":"f","χ":"ch","ψ":"ps","ω":"o"})
def slugify(s):
    s = "".join(c for c in unicodedata.normalize("NFD", s.lower()) if unicodedata.category(c) != "Mn")
    s = s.translate(GR)
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-") or "x"

TEAMS = {}
for r in rows("omades"):
    if r.get("Ομάδα"):
        TEAMS[r["Ομάδα"]] = r.get("Slug (URL)") or slugify(r["Ομάδα"])
REFS = {}
for r in rows("diaitites"):
    if r.get("Διαιτητής"):
        REFS[r["Διαιτητής"]] = {"slug": r.get("Slug (URL)") or slugify(r["Διαιτητής"]),
                                "assoc": r.get("Ένωση / Χώρα", ""), "foreign": r.get("Ξένος", "") == "Ναι"}

PAIRS = [("pen", "Πέναλτι"), ("yel", "Κίτρινες"), ("red", "Κόκκινες"), ("foul", "Φάουλ"), ("ann", "Ακυρ. γκολ")]
MATCHES = []
ALLM = {}
# Seasons still being filled in: kept off the site until they are removed from "hidden_seasons" in config.json,
# so that a past season appears all at once and not match by match.
HIDDEN = {str(x).strip() for x in CFG.get("hidden_seasons", [])}
PROGRESS = {}
for r in rows("agones"):
    if not (r.get("ID") and r.get("Γηπεδούχος") and r.get("Φιλοξενούμενος")):
        continue
    if r.get("Σεζόν") in HIDDEN:
        done = all((r.get(c) or "").strip() for c in ("Πέναλτι Γηπ", "Πέναλτι Φιλ", "Κίτρινες Γηπ", "Κίτρινες Φιλ"))
        d, n = PROGRESS.get(r["Σεζόν"], (0, 0)); PROGRESS[r["Σεζόν"]] = (d + done, n + 1)
        continue
    ALLM[r["ID"]] = {"id": r["ID"], "season": r["Σεζόν"], "phase": r.get("Φάση") or "Κανονική", "round": num(r["Αγωνιστική"]),
                     "date": pdate(r.get("Ημερομηνία", "")), "home": r["Γηπεδούχος"], "away": r["Φιλοξενούμενος"], "ref": r.get("Διαιτητής", ""), "var": r.get("VAR", "")}
    # A match appears on the site only once its card/penalty numbers are filled in.
    # Rows with these cells still empty (e.g. pasted fixtures) are skipped until completed.
    if not all((r.get(c) or "").strip() for c in ("Πέναλτι Γηπ", "Πέναλτι Φιλ", "Κίτρινες Γηπ", "Κίτρινες Φιλ")):
        continue
    m = {"id": r["ID"], "season": r["Σεζόν"], "phase": r.get("Φάση") or "Κανονική", "round": num(r["Αγωνιστική"]),
         "date": pdate(r.get("Ημερομηνία", "")), "home": r["Γηπεδούχος"], "away": r["Φιλοξενούμενος"],
         "gh": num(r["Γκολ Γηπ"]), "ga": num(r["Γκολ Φιλ"]), "ref": r.get("Διαιτητής", ""), "var": r.get("VAR", ""),
         "src": r.get("Πηγή", ""), "var_items": []}
    m["filled"] = set()
    for k, col in PAIRS:
        m[k + "_h"] = num(r.get(col + " Γηπ")); m[k + "_a"] = num(r.get(col + " Φιλ"))
        if (r.get(col + " Γηπ") or "").strip() or (r.get(col + " Φιλ") or "").strip(): m["filled"].add(k)
    MATCHES.append(m)
BYID = {m["id"]: m for m in MATCHES}
for r in rows("var"):
    m = BYID.get(r.get("ID αγώνα", ""))
    if m and r.get("Τύπος επέμβασης"):
        m["var_items"].append({"min": r.get("Λεπτό", ""), "type": r["Τύπος επέμβασης"],
                               "ben": r.get("Ωφελημένη ομάδα", ""), "desc": r.get("Περιγραφή", ""), "src": r.get("Πηγή", "")})
def minute_key(x):
    a = re.findall(r"\d+", x["min"]); return (int(a[0]) if a else 0, int(a[1]) if len(a) > 1 else 0)
for m in MATCHES:
    m["var_items"].sort(key=minute_key)
    m["var_h"] = sum(1 for v in m["var_items"] if v["ben"] == m["home"])
    m["var_a"] = sum(1 for v in m["var_items"] if v["ben"] == m["away"])
for m in MATCHES:  # make sure every name used has a page
    for t in (m["home"], m["away"]):
        TEAMS.setdefault(t, slugify(t))
    for p in (m["ref"], m["var"]):
        if p: REFS.setdefault(p, {"slug": slugify(p), "assoc": "", "foreign": False})

PHASE_ORDER = {"Κανονική": 0, "Πλέι οφ 1-4": 1, "Πλέι οφ 1-6": 1, "Πλέι οφ 5-8": 2, "Πλέι άουτ": 3}
MATCHES.sort(key=lambda m: (m["season"], PHASE_ORDER.get(m["phase"], 9), m["round"], m["date"] or datetime.min, m["home"]))
SEASONS = sorted({m["season"] for m in MATCHES}, reverse=True)
CUR = SEASONS[0] if SEASONS else ""
# What each season actually has: older seasons may be filled in with fewer columns (no fouls, no VAR log, no τηλεκριτική).
HAS = {s_: set().union(*[m["filled"] for m in MATCHES if m["season"] == s_]) for s_ in SEASONS}
for m in MATCHES:
    if m["var_items"]: HAS[m["season"]].add("var")
def has(s_, k): return k in HAS.get(s_, set())

# ---------------------------------------------------------------- τηλεκριτική
KIND_ORDER = {"Τηλεκριτικός": 0, "Δημοσιογράφος": 1}
CRIT = {}
for i, r in enumerate(rows_opt("sxoliastes")):
    n = r.get("Σχολιαστής", "")
    if n:
        CRIT[n] = {"name": n, "slug": r.get("Slug (URL)") or slugify(n), "kind": r.get("Ιδιότητα") or "Τηλεκριτικός",
                   "outlet": r.get("Μέσο", ""), "order": i,
                   "fem": (r.get("Φύλο", "") or "").strip().lower() in ("γυναίκα", "θηλυκό", "θ", "γ", "f")}
PH, PHBY = [], {}
WARN = []
for i, r in enumerate(rows_opt("faseis"), start=2):
    code, m = r.get("Κωδικός φάσης", ""), ALLM.get(r.get("ID αγώνα", ""))
    if not any(r.values()): continue
    if not code: WARN.append(f"Φάσεις γρ.{i}: λείπει ο Κωδικός φάσης"); continue
    if not m: WARN.append(f"Φάσεις γρ.{i}: το ID αγώνα «{r.get('ID αγώνα', '')}» δεν υπάρχει στους Αγώνες"); continue
    if code in PHBY: WARN.append(f"Φάσεις γρ.{i}: ο κωδικός «{code}» υπάρχει ήδη, αγνοήθηκε"); continue
    p = {"code": code, "m": m, "min": r.get("Λεπτό", ""), "cat": r.get("Κατηγορία", ""), "dec": r.get("Απόφαση διαιτητή", ""),
         "ben": r.get("Ωφελημένη ομάδα", ""), "var": r.get("Επέμβαση VAR", "") == "Ναι", "desc": r.get("Περιγραφή", ""),
         "video": r.get("Βίντεο", ""), "ops": {}}
    PH.append(p); PHBY[code] = p
for i, r in enumerate(rows_opt("gnomes"), start=2):
    p, c, v = PHBY.get(r.get("Κωδικός φάσης", "")), r.get("Σχολιαστής", ""), r.get("Ετυμηγορία", "")
    if not any(r.values()): continue
    if not p: WARN.append(f"Γνώμες γρ.{i}: ο κωδικός «{r.get('Κωδικός φάσης', '')}» δεν υπάρχει στις Φάσεις"); continue
    if v not in ("Σωστή", "Λάθος", "Εν μέρει", "Οριακή"): WARN.append(f"Γνώμες γρ.{i}: άγνωστη Ετυμηγορία «{v}»"); continue
    if not c: WARN.append(f"Γνώμες γρ.{i}: λείπει ο Σχολιαστής"); continue
    if p and c and v in ("Σωστή", "Λάθος", "Εν μέρει", "Οριακή"):
        CRIT.setdefault(c, {"name": c, "slug": slugify(c), "kind": "Τηλεκριτικός", "outlet": "", "order": 999, "fem": False})
        p["ops"][c] = {"v": v, "should": r.get("Τι έπρεπε να δοθεί", ""), "why": r.get("Αιτιολογία", ""), "src": r.get("Πηγή", "")}
WARN += [f"Φάσεις: η φάση «{p['code']}» δεν έχει καμία γνώμη, δεν εμφανίζεται" for p in PH if not p["ops"]]
WARN += [f"Φάσεις: η φάση «{p['code']}» δεν έχει Ωφελημένη ομάδα του αγώνα" for p in PH if p["ops"] and p["ben"] not in (p["m"]["home"], p["m"]["away"])]
PH = [p for p in PH if p["ops"]]
PH.sort(key=lambda p: (p["m"]["season"], PHASE_ORDER.get(p["m"]["phase"], 9), p["m"]["round"], p["m"]["date"] or datetime.min, p["m"]["home"], minute_key({"min": p["min"]})))
CRITICS = sorted([c for c in CRIT.values() if any(c["name"] in p["ops"] for p in PH)], key=lambda c: (KIND_ORDER.get(c["kind"], 2), c["order"], c["name"]))
# ---- official club statements about the refereeing of a match
ANN = []
for r in rows_opt("anakoinoseis"):
    m = ALLM.get(r.get("ID αγώνα", "")); t = r.get("Ομάδα", "")
    if m and t in (m["home"], m["away"]) and r.get("Περίληψη"):
        ANN.append({"m": m, "team": t, "date": pdate(r.get("Ημερομηνία", "")), "text": r["Περίληψη"], "link": r.get("Link", "")})
ANN.sort(key=lambda a: (a["date"] or datetime.min, a["m"]["date"] or datetime.min), reverse=True)
TK = bool(PH or ANN)
MIN_OPS = 2  # a verdict needs at least two opinions (σωστή / λάθος / εν μέρει) from the group
def consensus(p, journalists=False):
    grp = lambda c: (CRIT[c]["kind"] == "Δημοσιογράφος") == journalists
    ok = sum(1 for c, o in p["ops"].items() if grp(c) and o["v"] == "Σωστή")
    full = sum(1 for c, o in p["ops"].items() if grp(c) and o["v"] == "Λάθος")
    part = sum(1 for c, o in p["ops"].items() if grp(c) and o["v"] == "Εν μέρει")
    bad = full + part  # kept for display: everyone who said the referee was not right
    if not ok and not bad: return None, ok, bad
    if ok + bad < MIN_OPS: return "Μία γνώμη", ok, bad  # one voice is not a majority: no verdict, not counted anywhere
    # «Εν μέρει» is neutral: the referee erred, but less than the protesting team claims, so nobody "benefited".
    # The verdict is the largest of the three groups; Λάθος needs to beat both the others.
    if full > ok and full > part: return "Λάθος", ok, bad
    if ok > full and ok > part: return "Σωστή", ok, bad
    if part >= full and part > ok: return "Εν μέρει", ok, bad
    return "Ισοψηφία", ok, bad
def parts(p, journalists=False):
    return sum(1 for c, o in p["ops"].items() if (CRIT[c]["kind"] == "Δημοσιογράφος") == journalists and o["v"] == "Εν μέρει")
WEIGHT = {"Λάθος": 1, "Εν μέρει": 0}  # «εν μέρει» is neutral: it never counts for or against a team
WRONG = ("Λάθος",)
DECISIVE = ("Σωστή", "Λάθος", "Εν μέρει")
def nf(x):
    x = round(x, 1)
    return str(int(x)) if x == int(x) else f"{x:.1f}".replace(".", ",")

# ---- who did each critic side with: the referee or the team that protested
SHORT = {"Ολυμπιακός": "ΟΛΥ", "Παναθηναϊκός": "ΠΑΟ", "ΑΕΚ": "ΑΕΚ", "ΠΑΟΚ": "ΠΑΟΚ", "Άρης": "ΑΡΗΣ", "ΟΦΗ": "ΟΦΗ",
         "Αστέρας Τρίπολης": "ΑΣΤ", "Ατρόμητος": "ΑΤΡ", "Βόλος": "ΒΟΛ", "Ηρακλής": "ΗΡΑ", "Καλαμάτα": "ΚΑΛ",
         "Κηφισιά": "ΚΗΦ", "Λεβαδειακός": "ΛΕΒ", "Παναιτωλικός": "ΠΑΝ", "Λαμία": "ΛΑΜ", "Πανσερραϊκός": "ΠΣΕ",
         "Αστέρας Aktor": "ΑΣΤ", "ΑΕΛ": "ΑΕΛ", "Athens Kallithea": "ΚΑΛΛ", "Athens Kallithea FC": "ΚΑΛΛ"}
def short(t): return SHORT.get(t, t)
def protester(p):
    m = p["m"]
    if p["ben"] == m["home"]: return m["away"]
    if p["ben"] == m["away"]: return m["home"]
    return None
MIN_N, MIN_M = 10, 3  # a lean figure needs at least 10 decisive phases from at least 3 matches
def is_tele(name): return CRIT[name]["kind"] != "Δημοσιογράφος"
def _pro(p, team, v):
    """True if verdict v favours `team`: it protested and the critic said Λάθος,
    or the opponent protested and the critic said Σωστή."""
    if v == "Εν μέρει": return 0.5
    return float((v == "Λάθος") == (protester(p) == team))
def lean(cname, team, mode):
    """mode 'prot': phases where `team` protested · 'opp': where its opponent protested · 'all': both.
    Returns (n, rate of the critic in favour of team, rate of the other τηλεκριτικοί on the same phases)."""
    sel = []
    for p in PH:
        pr = protester(p)
        if not pr or team not in (p["m"]["home"], p["m"]["away"]): continue
        if mode == "prot" and pr != team: continue
        if mode == "opp" and pr == team: continue
        o = p["ops"].get(cname)
        if o and o["v"] in DECISIVE: sel.append((p, o["v"]))
    n = len(sel)
    if not n: return 0, None, None
    if len({p["m"]["id"] for p, _ in sel}) < MIN_M: n = min(n, MIN_N - 1)  # too few matches: treat as not enough data
    mine = sum(1 for p, v in sel if _pro(p, team, v)) / n
    oth = [(p, o["v"]) for p, _ in sel for c, o in p["ops"].items() if c != cname and is_tele(c) and o["v"] in DECISIVE]
    others = sum(1 for p, v in oth if _pro(p, team, v)) / len(oth) if oth else None
    return n, mine, others
def lean_teams():
    ts = {}
    for p in PH:
        if protester(p):
            for t in (p["m"]["home"], p["m"]["away"]): ts[t] = ts.get(t, 0) + 1
    big = {"Ολυμπιακός": 0, "Παναθηναϊκός": 1, "ΑΕΚ": 2, "ΠΑΟΚ": 3, "Άρης": 4}
    return [t for t, _ in sorted(ts.items(), key=lambda x: (big.get(x[0], 9), -x[1], x[0]))]

# ---------------------------------------------------------------- stats
KEYS = ["n", "pen_for", "pen_against", "var_for", "var_against", "red_opp", "red_own", "yel", "yel_opp", "foul", "foul_opp", "ann", "w", "d", "l"]
def side(m, team):
    h = team == m["home"]; o, p = ("h", "a") if h else ("a", "h")
    gf, ga = (m["gh"], m["ga"]) if h else (m["ga"], m["gh"])
    return {"n": 1, "pen_for": m["pen_" + o], "pen_against": m["pen_" + p], "var_for": m["var_" + o], "var_against": m["var_" + p],
            "red_opp": m["red_" + p], "red_own": m["red_" + o], "yel": m["yel_" + o], "yel_opp": m["yel_" + p], "foul": m["foul_" + o], "foul_opp": m["foul_" + p], "ann": m["ann_" + o],
            "w": int(gf > ga), "d": int(gf == ga), "l": int(gf < ga)}
def saldo(t): return (t["pen_for"] + t["var_for"] + t["red_opp"]) - (t["pen_against"] + t["var_against"] + t["red_own"])
def totals(ms, team):
    t = dict.fromkeys(KEYS, 0)
    for m in ms:
        if team in (m["home"], m["away"]):
            for k, v in side(m, team).items(): t[k] += v
    t["saldo"] = saldo(t); return t
def season_ms(s): return [m for m in MATCHES if m["season"] == s]

# ---------------------------------------------------------------- html helpers
PAGES = []  # (path, priority) for sitemap
def rel(frm, to):
    """relative link from page dir `frm` to page dir `to` (both like 'omades/paok/'; '' = home)."""
    up = "../" * frm.count("/")
    href = up + to
    if PREVIEW:
        href += "index.html"
    return href or "./"
def esc(s): return escape(str(s), quote=True)
def sg(v): return f"+{v}" if v > 0 else str(v)
def cls(v): return "pos" if v > 0 else "neg" if v < 0 else "nil"
def fdate(d): return d.strftime("%d/%m/%Y") if d else ""
def team_link(here, t): return f'<a href="{rel(here, "omades/" + TEAMS[t] + "/")}">{esc(t)}</a>'
def ref_link(here, p):
    if not p: return "—"
    return f'<a href="{rel(here, "diaitites/" + REFS[p]["slug"] + "/")}">{esc(p)}</a>'
def match_path(m): return f"agonas/{m['season']}/{slugify(m['home'])}-{slugify(m['away'])}-{slugify(m['phase'])}-{m['round']}/"
MATCHPATHS = set()
def match_href(here, m, anchor=""):
    mp = match_path(m)
    if mp in MATCHPATHS: return rel(here, mp) + (f"#{anchor}" if anchor else "")
    return rel(here, round_path(m)) + (f"#{anchor}" if anchor else "")
def round_path(m): return f"agonistiki/{m['season']}/{slugify(m['phase'])}-{m['round']}/"
def round_gen(m): return f"{m['round']}ης αγωνιστικής" + ("" if m["phase"] == "Κανονική" else f" ({m['phase']})")
def round_label(m): return f"{m['round']}η αγωνιστική" + ("" if m["phase"] == "Κανονική" else f" ({m['phase']})")

def athens_tz(utc):
    """Greek local time: UTC+3 from the last Sunday of March to the last Sunday of October (01:00 UTC), else UTC+2."""
    def last_sunday(y, m):
        d = datetime(y, m, 31, 1, tzinfo=timezone.utc)
        return d - timedelta(days=(d.weekday() + 1) % 7)
    y = utc.year
    return timezone(timedelta(hours=3 if last_sunday(y, 3) <= utc < last_sunday(y, 10) else 2))
def to_athens(dt): return dt.astimezone(athens_tz(dt.astimezone(timezone.utc)))
NOW = to_athens(datetime.now(timezone.utc))
# "Τελευταία ενημέρωση" = when the data last changed, not when the site was rebuilt.
# The previous build publishes data-stamp.json; if the sheets are identical we keep its time.
import hashlib
DATA_HASH = hashlib.sha256("".join(k + "\0" + SEEN[k] for k in sorted(SEEN)).encode("utf-8")).hexdigest()
DATA_TIME = NOW
if not LOCAL:
    try:
        req = urllib.request.Request(SITE + "/data-stamp.json", headers={"User-Agent": "refstats-build"})
        with urllib.request.urlopen(req, timeout=20) as r:
            prev = json.loads(r.read().decode("utf-8"))
        if prev.get("hash") == DATA_HASH and prev.get("updated"):
            DATA_TIME = to_athens(datetime.fromisoformat(prev["updated"]))
    except Exception as e:
        print(f"Σημείωση: δεν διαβάστηκε το προηγούμενο data-stamp ({e}), κρατάω την τρέχουσα ώρα.")
UPDATED = DATA_TIME.strftime("%d/%m/%Y %H:%M")

GA4 = (CFG.get("ga4_id") or "").strip()
POLL = (CFG.get("poll_api") or "").strip().rstrip("/")  # Cloudflare Worker for readers' votes; empty = no polls
if GA4 and not re.fullmatch(r"G-[A-Z0-9]+", GA4):
    print(f"Προειδοποίηση: το ga4_id «{GA4}» δεν μοιάζει με κωδικό GA4 (G-XXXXXXX) και αγνοήθηκε.")
    GA4 = ""
CONSENT = ""
if GA4:
    CONSENT = """<div id="ck" hidden role="dialog" aria-label="Cookies" style="position:fixed;left:16px;right:16px;bottom:calc(16px + env(safe-area-inset-bottom,0px));max-width:560px;margin:0 auto;background:var(--surface);color:var(--ink);border:1px solid var(--line);border-radius:10px;box-shadow:0 6px 24px rgba(0,0,0,.18);padding:14px 16px;z-index:50;font-size:14px">
<p style="margin:0 0 10px">Με τη συγκατάθεσή σου χρησιμοποιούμε cookies του Google Analytics για να μετράμε την επισκεψιμότητα. <a href="/aporrito/">Περισσότερα</a></p>
<div style="display:flex;gap:8px;flex-wrap:wrap"><button type="button" data-c="yes" style="font:inherit;font-weight:600;padding:8px 14px;border-radius:6px;border:1px solid var(--ink);background:var(--ink);color:var(--bg);cursor:pointer">Αποδοχή</button><button type="button" data-c="no" style="font:inherit;font-weight:600;padding:8px 14px;border-radius:6px;border:1px solid var(--ink);background:var(--surface);color:var(--ink);cursor:pointer">Απόρριψη</button></div></div>
<script>(function(){var id="%s",b=document.getElementById("ck"),c;
function load(){if(window.gtag)return;var s=document.createElement("script");s.async=true;s.src="https://www.googletagmanager.com/gtag/js?id="+id;document.head.appendChild(s);window.dataLayer=window.dataLayer||[];window.gtag=function(){dataLayer.push(arguments)};gtag("js",new Date());gtag("config",id);}
try{c=localStorage.getItem("rs_consent")}catch(e){}
if(c==="yes")load();else if(c!=="no")b.hidden=false;
b.addEventListener("click",function(e){var v=e.target.getAttribute("data-c");if(!v)return;try{localStorage.setItem("rs_consent",v)}catch(x){}b.hidden=true;if(v==="yes")load();});
var l=document.getElementById("ckset");if(l)l.addEventListener("click",function(e){e.preventDefault();try{localStorage.removeItem("rs_consent")}catch(x){}b.hidden=false;});})();</script>""" % GA4

CONTACT = (CFG.get("contact_email") or "info@refstats.gr").strip()
X_HANDLE = (CFG.get("x") or "").rstrip("/").rsplit("/", 1)[-1]
X_SITE = f'<meta name="twitter:site" content="@{X_HANDLE}">' if X_HANDLE else ""
SOCIAL = [(k, v) for k, v in (("Instagram", CFG.get("instagram") or "https://www.instagram.com/refstats.gr/"), ("X", CFG.get("x") or "")) if v]
def mail_link():
    """Address assembled by app.js, so it is not in the HTML in plain form (fewer spam bots)."""
    u, d = CONTACT.split("@")
    return f'<a class="em" href="#" data-u="{esc(u)}" data-d="{esc(d)}">{esc(u)} [at] {esc(d)}</a>'
def page(path, title, desc, body, priority="0.6", canonical=None):
    here = path
    nav = [("", "Ομάδες"), ("diaitites/", "Διαιτητές"), ("agonistiki/", "Αγωνιστικές")] + ([("tilekritiki/", "Τηλεκριτική")] if TK else []) + [("methodologia/", "Μεθοδολογία")]
    sec = path.split("/")[0] + "/" if path else ""
    if sec in ("agonas/", "orismoi/"): sec = "agonistiki/"
    navh = "".join(f'<a href="{rel(here, p)}"{" aria-current=\"page\"" if (p == sec or (p == "" and sec in ("", "sezon/"))) else ""}>{l}</a>' for p, l in nav)
    can = SITE + "/" + (canonical if canonical is not None else path)
    html = f"""<!doctype html>
<html lang="el">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>{esc(title)}</title>
<meta name="description" content="{esc(desc)}">
<link rel="canonical" href="{esc(can)}">
<meta property="og:type" content="website"><meta property="og:site_name" content="refstats.gr">
<meta property="og:title" content="{esc(title)}"><meta property="og:description" content="{esc(desc)}"><meta property="og:url" content="{esc(can)}">
<meta property="og:locale" content="el_GR"><meta property="og:image" content="{SITE}/assets/og.jpg"><meta property="og:image:width" content="1200"><meta property="og:image:height" content="630"><meta property="og:image:alt" content="refstats.gr · Στατιστικά διαιτησίας Super League">
<meta name="twitter:card" content="summary_large_image">{X_SITE}<meta name="twitter:title" content="{esc(title)}"><meta name="twitter:description" content="{esc(desc)}"><meta name="twitter:image" content="{SITE}/assets/og.jpg">
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'%3E%3Crect x='9' y='4' width='14' height='22' rx='2' fill='%23F2C230' transform='rotate(-9 16 16)'/%3E%3C/svg%3E">
<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Fira+Sans+Extra+Condensed:wght@500;700;800&family=Commissioner:wght@400;500;600&display=swap">
<link rel="stylesheet" href="{"../" * here.count("/")}assets/style.css">
</head>
<body>
<div class="wrap">
<header class="mast">
  <a class="logo" href="{rel(here, "")}"><span class="yc" aria-hidden="true"></span><span>refstats<small>.gr</small></span><abbr class="beta" title="Δοκιμαστική λειτουργία: τα δεδομένα συμπληρώνονται και ελέγχονται διαρκώς">BETA</abbr></a>
  <nav class="top">{navh}</nav>
</header>
<main>
{body}
</main>
<footer>
  <p class="betanote"><b>BETA</b> · Το refstats.gr είναι σε δοκιμαστική λειτουργία: συμπληρώνουμε σεζόν, φάσεις και ανακοινώσεις και τα στοιχεία ανανεώνονται διαρκώς. Βρήκες λάθος; Γράψε μας στο {mail_link()}.</p>
  <p>refstats.gr · Ανεξάρτητη καταγραφή στατιστικών διαιτησίας της Super League. Δεν σχετίζεται με την ΕΠΟ, την ΚΕΔ ή τη Super League.</p>
  <p>Τελευταία ενημέρωση: {UPDATED} · <a href="{rel(here, "methodologia/")}">Μεθοδολογία</a> · <a href="{rel(here, "aporrito/")}">Πολιτική απορρήτου</a>{' · <a href="#" id="ckset">Ρυθμίσεις cookies</a>' if GA4 else ""} · Επικοινωνία: {mail_link()}{"".join(f' · <a href="{esc(u)}" rel="me noopener" target="_blank">{k}</a>' for k, u in SOCIAL)}</p>
</footer>
</div>
<script src="{"../" * here.count("/")}assets/app.js" defer></script>
{CONSENT}
</body>
</html>"""
    d = os.path.join(OUT, path)
    os.makedirs(d, exist_ok=True)
    open(os.path.join(d, "index.html"), "w", encoding="utf-8").write(html)
    if canonical is None:
        PAGES.append((path, priority))

METRICS = [
    ("saldo", "Ισοζύγιο", "Ισοζύγιο: (πέναλτι + VAR + κόκκινες υπέρ) − (πέναλτι + VAR + κόκκινες κατά). Κόκκινες υπέρ: αποβολές αντιπάλων."),
    ("pen_for|pen_against", "Πέναλτι", "Υπέρ: πέναλτι που δόθηκαν υπέρ της ομάδας (από τον διαιτητή ή μετά από VAR). Κατά: πέναλτι που δόθηκαν κατά της ομάδας."),
    ("var_for|var_against", "VAR", "Υπέρ: επεμβάσεις VAR που άλλαξαν απόφαση υπέρ της ομάδας. Κατά: επεμβάσεις που άλλαξαν απόφαση κατά της ομάδας."),
    ("red_opp|red_own", "Κόκκινες", "Υπέρ: αποβολές αντιπάλων. Κατά: αποβολές παικτών της ομάδας (μαζί με τη 2η κίτρινη)."),
    ("yel_opp|yel", "Κίτρινες", "Υπέρ: κίτρινες σε αντιπάλους. Κατά: κίτρινες σε παίκτες της ομάδας."),
    ("foul_opp|foul", "Φάουλ", "Υπέρ: φάουλ που σφυρίχτηκαν υπέρ της ομάδας (τα έκανε ο αντίπαλος). Κατά: φάουλ που έκανε η ομάδα."),
    ("ann", "Ακυρωθέντα γκολ", "Γκολ της ομάδας που δεν μέτρησαν."),
]
METRIC_KEYS = [k for m, _, _ in METRICS for k in m.split("|")]

def board(here, T, season=None):
    """prerendered saldo board; app.js re-sorts it for the other metrics using data-* attributes."""
    T = sorted(T, key=lambda t: (-t["saldo"], t["team"]))
    mx = max([abs(t["saldo"]) for t in T] + [1])
    out = []
    for i, t in enumerate(T):
        v = t["saldo"]; w = abs(v) / mx * 50
        data = " ".join(f'data-{k.replace("_", "-")}="{t[k]}"' for k in METRIC_KEYS)
        out.append(f'<div class="row{" top" if i < 3 else ""}" {data}><span class="rk">{i+1}</span>'
                   f'<span class="nm">{team_link(here, t["team"])}<span>{t["n"]} αγ.</span></span>'
                   f'<span class="track"><span class="zero"></span><span class="b2"></span><span class="b" style="background:var({"--pos" if v >= 0 else "--neg"});left:{50 if v >= 0 else 50 - w:.2f}%;width:{w:.2f}%"></span></span>'
                   f'<span class="val {cls(v)}">{sg(v)}</span></div>')
    need = {"var_for|var_against": "var", "foul_opp|foul": "foul", "ann": "ann", "red_opp|red_own": "red"}
    mets = [x for x in METRICS if season is None or x[0] not in need or has(season, need[x[0]])]
    note0 = METRICS[0][2] if season is None or has(season, "var") else "Ισοζύγιο: (πέναλτι + κόκκινες υπέρ) − (πέναλτι + κόκκινες κατά). Κόκκινες υπέρ: αποβολές αντιπάλων. Για αυτή τη σεζόν δεν έχουν καταγραφεί επεμβάσεις VAR."
    chips = "".join(f'<button type="button" data-m="{k}" data-note="{esc(note0 if k == "saldo" else n)}"{" aria-pressed=\"true\"" if k == "saldo" else " aria-pressed=\"false\""}>{l}</button>' for k, l, n in mets)
    return (f'<div class="chips" id="metricChips">{chips}</div><p class="formula" id="formula">{esc(note0)}</p>'
            '<div class="sortby" id="sortBy" hidden><span>Ταξινόμηση:</span>'
            '<button type="button" data-s="diff" aria-pressed="true">Διαφορά<i></i></button>'
            '<button type="button" data-s="for" aria-pressed="false">Υπέρ<i></i></button>'
            '<button type="button" data-s="against" aria-pressed="false">Κατά<i></i></button></div>'
            f'<div class="board" id="board">{"".join(out)}</div>')

def season_switch(here, s, cur_path="", old_path="sezon/{}/"):
    if len(SEASONS) < 2: return ""
    opts = "".join(f'<option value="{rel(here, cur_path if x == CUR else old_path.format(x))}"{" selected" if x == s else ""}>{x}</option>' for x in SEASONS)
    return f'<label class="season" for="seasonSel">Σεζόν <select id="seasonSel" data-nav>{opts}</select></label>'

def rounds_of(ms):
    seen = {}
    for m in ms: seen.setdefault((PHASE_ORDER.get(m["phase"], 9), m["round"], m["phase"]), m)
    return [seen[k] for k in sorted(seen)]

def _leader(items, key, low=False):
    """items: list of (name, value). Returns (value, [names]) for the max (or min)."""
    items = [x for x in items if x[1] is not None]
    if not items: return None, []
    v = (min if low else max)(x[1] for x in items)
    return v, sorted(n for n, x in items if x == v)

def podiums(here, ms, T):
    if not ms: return ""
    n = len(ms); hv = has(ms[0]["season"], "var")
    pen = sum(m["pen_h"] + m["pen_a"] for m in ms); red = sum(m["red_h"] + m["red_a"] for m in ms)
    yel = sum(m["yel_h"] + m["yel_a"] for m in ms); var = sum(len(m["var_items"]) for m in ms)
    vann = defaultdict(int)
    for m in ms:
        for v in m["var_items"]:
            if v["type"] == "Ακυρώθηκε γκολ" and v["ben"] in (m["home"], m["away"]):
                vann[m["away"] if v["ben"] == m["home"] else m["home"]] += 1
    strip = (f'<div class="tot"><span class="t-pen"><b>{pen}</b> πέναλτι</span><span class="t-red"><b>{red}</b> κόκκινες</span>'
             + (f'<span class="t-ann"><b>{sum(vann.values())}</b> γκολ ακυρώθηκαν από VAR</span><span class="t-var"><b>{var}</b> επεμβάσεις VAR</span>' if hv else "") +
             f'<span class="t-yel"><b>{yel}</b> κίτρινες</span><span class="t-n">{n} αγώνες</span></div>')
    nt = len(T) or 1
    by = {t["team"]: t for t in T}
    def names(lst, kind):
        if not lst: return "—"
        link = (lambda x: team_link(here, x)) if kind == "team" else (lambda x: ref_link(here, x))
        return ", ".join(link(x) for x in lst[:2]) + (f" +{len(lst) - 2}" if len(lst) > 2 else "")
    cards = []
    def card(cls_, label, val, sub, who, kind):
        tag = '<i class="rf">ΔΙΑΙΤ.</i>' if kind == "ref" else ""
        cards.append(f'<div class="pod {cls_}"><span class="pl">{label}</span><b class="pv">{val}</b><span class="ps">{sub}</span>'
                     f'<span class="pw">{tag}{names(who, kind)}</span></div>')
    v, w = _leader([(t["team"], t["saldo"]) for t in T], "saldo")
    card("c-green", "Θετικότερο ισοζύγιο", sg(v), "ισοζύγιο διαιτησίας", w, "team")
    v, w = _leader([(t["team"], t["saldo"]) for t in T], "saldo", low=True)
    card("c-red", "Αρνητικότερο ισοζύγιο", sg(v), "ισοζύγιο διαιτησίας", w, "team")
    avgp = sum(t["pen_for"] for t in T) / nt
    v, w = _leader([(t["team"], t["pen_for"]) for t in T], "pen_for")
    card("c-orange", "Περισσότερα πέναλτι υπέρ", v, f"πέναλτι · μ.ο. ανά ομάδα {avgp:.1f}".replace(".", ","), w, "team")
    v, w = _leader([(t["team"], t["pen_against"]) for t in T], "pen_against")
    card("c-purple", "Περισσότερα πέναλτι κατά", v, f"πέναλτι · μ.ο. ανά ομάδα {avgp:.1f}".replace(".", ","), w, "team")
    avgr = sum(t["red_own"] for t in T) / nt
    v, w = _leader([(t["team"], t["red_own"]) for t in T], "red_own")
    card("c-wine", "Περισσότερες κόκκινες", v, f"αποβολές · μ.ο. ανά ομάδα {avgr:.1f}".replace(".", ","), w, "team")
    if not hv: pass
    elif vann:
        v, w = _leader(list(vann.items()), "ann")
        card("c-blue", "Το VAR ακύρωσε τα περισσότερα γκολ", v, ("ακυρωθέν γκολ" if v == 1 else "ακυρωθέντα γκολ") + " μετά από VAR", w, "team")
    else:
        card("c-blue", "Το VAR ακύρωσε τα περισσότερα γκολ", 0, "κανένα γκολ δεν ακυρώθηκε από VAR", [], "team")
    byref = defaultdict(list)
    for m in ms:
        if m["ref"]: byref[m["ref"]].append(m)
    mn = 3 if any(len(l) >= 3 for l in byref.values()) else 1
    rs = {p: l for p, l in byref.items() if len(l) >= mn}
    cpm = [(p, round(sum(m["yel_h"] + m["yel_a"] + m["red_h"] + m["red_a"] for m in l) / len(l), 1)) for p, l in rs.items()]
    v, w = _leader(cpm, "c")
    card("c-yellow", "Ο πιο αυστηρός διαιτητής", f"{v:.1f}".replace(".", ",") if v is not None else "—", f"κάρτες ανά αγώνα · τουλάχιστον {mn} αγώνες", w, "ref")
    ppm = [(p, round(sum(m["pen_h"] + m["pen_a"] for m in l) / len(l), 2)) for p, l in rs.items()]
    v, w = _leader(ppm, "p")
    card("c-pink", "Ο διαιτητής των πέναλτι", f"{v:.2f}".rstrip("0").rstrip(".").replace(".", ",") if v is not None else "—", f"πέναλτι ανά αγώνα · τουλάχιστον {mn} αγώνες", w, "ref")
    return f'{strip}<h2 class="podh"><span>Τα ρεκόρ της σεζόν</span></h2><div class="pods">{"".join(cards)}</div>'

def votes_txt(p):
    """'τηλεκριτικοί: 2 λάθος · 1 εν μέρει · 1 σωστή' — the partial votes are never folded into the full ones."""
    c, ok, bad = consensus(p); part = parts(p); full = bad - part
    bits = [f"{full} λάθος"] + ([f"{part} εν μέρει"] if part else []) + [f"{ok} σωστή"]
    return "τηλεκριτικοί: " + " · ".join(bits)
NOTHING = {"τίποτα", "τιποτα", "-", "—", "δεν δόθηκε", "δεν δοθηκε", "κανένα", "καμία"}
def err_line(p):
    """Category and decision without repeating words:
    'Πέναλτι'+'Πέναλτι' → 'Πέναλτι που δόθηκε', 'Κόκκινη κάρτα'+'Τίποτα' → 'Κόκκινη κάρτα που δεν δόθηκε',
    'Πέναλτι'+'Φάουλ' → 'Πέναλτι · δόθηκε φάουλ'."""
    cat, dec = p["cat"].strip(), p["dec"].strip()
    c, d = cat.lower(), dec.lower()
    if not dec: return cat
    if d.startswith(("κατοχυρώθηκε", "ακυρώθηκε")):  # goals: 'Γκολ – οφσάιντ · κατοχυρώθηκε'
        d1 = dec.split()[0].lower()
        return f"{cat} · {d1}" if c.startswith("γκολ") else f"{cat} · {dec[0].lower() + dec[1:]}"
    if d in NOTHING or d.startswith("δεν δόθηκε") or d.startswith("δεν δοθηκε"): return f"{cat} που δεν δόθηκε"
    if d == c or d in ("δόθηκε " + c, "δόθηκε") or (c.split()[0] in d and not d.startswith("δεν")):
        return f"{cat} που δόθηκε"
    d0 = dec[0].lower() + dec[1:] if not dec[:2].isupper() else dec
    return f"{cat} · δόθηκε {d0}" if not d.startswith(("δόθηκε", "ακυρώθηκε", "κατοχυρώθηκε")) else f"{cat} · {d0}"
def season_errors(path, s, limit=8, recent_rounds=2):
    """Home: only the errors of the last `recent_rounds` rounds (the rest of the season is one click away).
    Past seasons: the latest `limit` errors."""
    allph = [p for p in PH if p["m"]["season"] == s and consensus(p)[0] in WRONG]
    if not any(p["m"]["season"] == s for p in PH) and s != CUR: return ""  # no τηλεκριτική recorded for that season
    if not PH: return ""
    rkey = lambda m: (PHASE_ORDER.get(m["phase"], 9), m["round"], m["phase"])
    last = [rkey(m) for m in rounds_of(season_ms(s))][-recent_rounds:] if s == CUR else None
    ph = [p for p in allph if last is None or rkey(p["m"]) in last]
    ph = list(reversed(ph))[:limit]  # newest first (PH is in chronological order)
    if last:
        rl = [m for m in rounds_of(season_ms(s)) if rkey(m) in last]
        ph_ = rl[-1]["phase"]
        span = "–".join(f'{m["round"]}ης' for m in rl) + " αγωνιστικής" + ("" if ph_ == "Κανονική" else f" ({ph_})")
        head = f'<h2 class="podh"><span>Τα λάθη της {span}</span></h2>'
    else:
        head = '<h2 class="podh"><span>Τα λάθη της σεζόν</span></h2>'
    links = (f'<a href="{rel(path, "tilekritiki/isozygio/")}">Ποιος ευνοήθηκε, ποιος αδικήθηκε</a> · '
             f'<a href="{rel(path, "tilekritiki/")}">Όλες οι φάσεις</a>')
    tot = f'{len(allph)} λάθ{"ος" if len(allph) == 1 else "η"} στη σεζόν κατά την πλειοψηφία των τηλεκριτικών'
    if not ph:
        what = "στις τελευταίες αγωνιστικές" if last else "ακόμα"
        return f'{head}<p class="lead">Καμία απόφαση δεν κρίθηκε λάθος {what}. {tot}. {links}</p>'
    rows = []
    for p in ph:
        m = p["m"]; bm = BYID.get(m["id"]); c, ok, bad = consensus(p)
        rp = round_path(m); href = match_href(path, m, ph_anchor(p)) if (match_path(m) in MATCHPATHS or rp in ROUNDPATHS) else rel(path, "tilekritiki/")
        score = f' {bm["gh"]}–{bm["ga"]}' if bm else ""
        rows.append(f'<a class="er" href="{href}"><span class="er-m">{esc(m["home"])}–{esc(m["away"])}{score} · {round_label(m)}</span>'
                    f'<span class="er-p"><b>{esc(p["min"])}\'</b> {esc(err_line(p))}</span>'
                    f'<span class="er-w">Ωφελήθηκε: <b>{esc(p["ben"])}</b> · {votes_txt(p)}</span><span class="er-v bad">Λάθος</span></a>')
    return f'{head}<p class="lead">{tot}. {links}</p><div class="ers">{"".join(rows)}</div>'

def season_lead(path, s, ms, last, nvar):
    parts = [f"{len(ms)} αγώνες"]
    if has(s, "var"): parts.append(f"{nvar} επεμβάσεις VAR που άλλαξαν απόφαση")
    if s != CUR: parts.append("ολοκληρωμένη σεζόν (κανονική διάρκεια, πλέι οφ και πλέι άουτ)" if any(m["phase"] != "Κανονική" for m in ms) else "ολοκληρωμένη σεζόν")
    elif last: parts.append(f'έως την <a href="{rel(path, round_path(last))}">{round_label(last)}</a>')
    return " · ".join(parts)

def home_page(s, path):
    ms = season_ms(s)
    teams = sorted({t for m in ms for t in (m["home"], m["away"])})
    T = [dict(totals(ms, t), team=t) for t in teams]
    last = rounds_of(ms)[-1] if ms else None
    nvar = sum(len(m["var_items"]) for m in ms)
    _pp = podiums(path, ms, T); _i = _pp.find('<h2 class="podh">')
    _pod = (_pp[:_i], _pp[_i:]) if _i >= 0 else ("", _pp)  # season totals strip, then the records
    body = f"""<div class="headrow"><div><h1>Ισοζύγιο διαιτησίας Super League {s}</h1>
<p class="lead">{season_lead(path, s, ms, last, nvar)}.</p></div>{season_switch(path, s)}</div>
{_pod[0]}
{orismoi_teaser(path) if path == "" else ""}
{season_errors(path, s)}
{_pod[1]}
<h2>Ισοζύγιο ανά ομάδα</h2>
{board(path, T, s)}
<p class="note">Το ισοζύγιο μετράει αποφάσεις, όχι λάθη. Μια ομάδα που επιτίθεται περισσότερο κερδίζει φυσιολογικά περισσότερα πέναλτι. Δες τη <a href="{rel(path, "methodologia/")}">μεθοδολογία</a>.</p>{'<script type="application/ld+json">' + json.dumps({"@context": "https://schema.org", "@type": "WebSite", "name": "refstats.gr", "url": SITE + "/", "inLanguage": "el", "description": "Στατιστικά διαιτησίας Super League: πέναλτι, κάρτες, VAR και τηλεκριτική.", "publisher": {"@type": "Organization", "name": "refstats.gr", "url": SITE + "/", "email": CONTACT, "sameAs": [u for _, u in SOCIAL]}}, ensure_ascii=False) + '</script>' if path == "" else ""}"""
    title = f"Στατιστικά διαιτησίας Super League {s} · refstats.gr" if path == "" else f"Ισοζύγιο διαιτησίας Super League {s} · refstats.gr"
    desc = f"Πέναλτι, κάρτες και επεμβάσεις VAR υπέρ και κατά κάθε ομάδας της Super League {s}, αγώνα προς αγώνα."
    page(path, title, desc, body, "1.0" if path == "" else "0.7")

def kpis(items):
    return '<div class="kpis">' + "".join(f'<div class="kpi"><span>{l}</span><b class="{c}">{v}</b></div>' for l, v, c in items) + "</div>"

def match_table(here, ms, team=None):
    multi = len({m["season"] for m in ms}) > 1
    h = ('<tr>' + ('<th>Σεζόν</th>' if multi else '') + '<th>Αγ.</th><th>Ημ/νία</th><th class="l">Αγώνας</th><th>Σκορ</th><th class="l">Διαιτητής</th><th>Πέναλτι</th><th>Κάρτες</th><th>VAR</th></tr>')
    rws = []
    for m in sorted(ms, key=lambda m: (m["season"], PHASE_ORDER.get(m["phase"], 9), m["round"]), reverse=True):
        rws.append(f'<tr>{"<td>" + m["season"] + "</td>" if multi else ""}<td><a href="{rel(here, round_path(m))}">{m["round"]}{"" if m["phase"] == "Κανονική" else "*"}</a></td><td>{fdate(m["date"])}</td>'
                   f'<td class="l">{team_link(here, m["home"])} – {team_link(here, m["away"])}</td><td><a href="{match_href(here, m)}">{m["gh"]}–{m["ga"]}</a></td>'
                   f'<td class="l">{ref_link(here, m["ref"])}</td><td>{m["pen_h"]}–{m["pen_a"]}</td>'
                   f'<td><i class="cy"></i>{m["yel_h"]}–{m["yel_a"]} <i class="cr"></i>{m["red_h"]}–{m["red_a"]}</td><td>{m["var_h"]}–{m["var_a"]}</td></tr>')
    return f'<div class="tablewrap"><table class="t">{h}{"".join(rws)}</table></div><p class="note">Στις στήλες με δύο νούμερα, πρώτα ο γηπεδούχος.</p>'

def var_list(here, ms, team=None):
    items = [(m, v) for m in ms for v in m["var_items"]]
    if not items: return '<p class="note">Δεν έχει καταγραφεί επέμβαση VAR που να άλλαξε απόφαση.</p>'
    out = []
    for m, v in sorted(items, key=lambda x: (x[0]["season"], PHASE_ORDER.get(x[0]["phase"], 9), x[0]["round"], minute_key(x[1])), reverse=True):
        tag = ""
        if team:
            tag = '<span class="pill pos">υπέρ</span>' if v["ben"] == team else '<span class="pill neg">κατά</span>' if v["ben"] else ""
        src = f' · <a href="{esc(v["src"])}" rel="nofollow noopener" target="_blank">πηγή</a>' if v["src"].startswith("http") else ""
        out.append(f'<li><div class="vh"><b>{esc(v["min"])}\'</b> {esc(v["type"])} · υπέρ {esc(v["ben"] or "—")} {tag}</div>'
                   f'<div class="vd">{esc(v["desc"])}</div><div class="vm"><a href="{rel(here, round_path(m))}">{round_label(m)}</a> · {esc(m["home"])}–{esc(m["away"])}{src}</div></li>')
    return f'<ul class="varlist">{"".join(out)}</ul>'

def team_page(team):
    path = f"omades/{TEAMS[team]}/"
    ms = [m for m in MATCHES if team in (m["home"], m["away"])]
    last_s = max((m["season"] for m in ms), default=CUR)
    cur = [m for m in ms if m["season"] == last_s]
    t = totals(cur, team)
    allt = totals(ms, team)
    k = kpis([("Ισοζύγιο", sg(t["saldo"]), cls(t["saldo"])), ("Πέναλτι υπέρ / κατά", f'{t["pen_for"]} / {t["pen_against"]}', ""),
              ("VAR υπέρ / κατά", f'{t["var_for"]} / {t["var_against"]}' if has(last_s, "var") else "—", ""), ("Κόκκινες υπέρ / κατά", f'{t["red_opp"]} / {t["red_own"]}', ""),
              ("Κίτρινες υπέρ / κατά", f'{t["yel_opp"]} / {t["yel"]}', ""), ("Αγώνες", t["n"], "")])
    # by referee, all seasons
    byref = defaultdict(list)
    for m in ms:
        if m["ref"]: byref[m["ref"]].append(m)
    items = [(ref_link(path, p), team, lst) for p, lst in sorted(byref.items(), key=lambda x: (-len(x[1]), x[0]))]
    body = f"""<p class="crumb"><a href="{rel(path, "")}">Ομάδες</a> / {esc(team)}</p>
<h1>{esc(team)}: στατιστικά διαιτησίας</h1>
<p class="lead">{"Σεζόν " + last_s if last_s == CUR else "Τελευταία σεζόν στη Super League (" + last_s + ")"}: {t["w"]} νίκες, {t["d"]} ισοπαλίες, {t["l"]} ήττες σε {t["n"]} αγώνες.</p>
{k}{team_seasons(path, team, ms)}
<h2>Με κάθε διαιτητή</h2>
<p class="lead">Πώς πήγε η ομάδα με κάθε διαιτητή, σε όλες τις καταγεγραμμένες σεζόν. Πάτησε μια στήλη για ταξινόμηση.</p>
{perf_table("Διαιτητής", items)}
{team_ph(path, team)}{ann_block(path, [a for a in ANN if a["team"] == team])}
<h2>Φάσεις VAR</h2>
{var_list(path, ms, team)}
<h2>Αγώνες</h2>
{match_table(path, ms, team)}"""
    page(path, f"{team}: διαιτητές, πέναλτι, VAR · Super League {last_s}",
         f"Ισοζύγιο διαιτησίας του {team} στη Super League {last_s}: πέναλτι υπέρ και κατά, κάρτες, επεμβάσεις VAR και στατιστικά με κάθε διαιτητή.", body, "0.8")

def perf_table(label, items):
    """items: (name_html, team, matches). One row per item: how `team` did in those matches, υπέρ–κατά."""
    def pair(a, b): return f'<td data-v="{a - b}"><span class="pos">{a}</span>–<span class="neg">{b}</span></td>'
    tr = ""
    for name, team, ms in items:
        mm = totals(ms, team); vm = [m for m in ms if has(m["season"], "var")]; vt = totals(vm, team) if vm else None
        tr += (f'<tr><td class="l">{name}</td><td data-v="{mm["n"]}">{mm["n"]}</td>'
               f'<td data-v="{(mm["w"] - mm["l"]) / mm["n"]:.3f}">{mm["w"]}-{mm["d"]}-{mm["l"]}</td>'
               + pair(mm["pen_for"], mm["pen_against"]) + pair(mm["yel_opp"], mm["yel"]) + pair(mm["red_opp"], mm["red_own"])
               + (pair(vt["var_for"], vt["var_against"]) if vt else '<td data-v="-99" class="nil">—</td>') + '</tr>')
    allvar = all(has(m["season"], "var") for _, _, ms in items for m in ms)
    return (f'<div class="tablewrap"><table class="t sortable rteams"><thead><tr><th class="l">{label}</th><th>Αγώνες</th><th>Ν-Ι-Η</th>'
            '<th>Πέναλτι<br><small>υπέρ–κατά</small></th><th>Κίτρινες<br><small>υπέρ–κατά</small></th><th>Κόκκινες<br><small>υπέρ–κατά</small></th><th>VAR<br><small>υπέρ–κατά</small></th>'
            f'</tr></thead><tbody>{tr}</tbody></table></div>'
            '<p class="note">Υπέρ: υπέρ της ομάδας (π.χ. κίτρινες υπέρ = κίτρινες στους αντιπάλους της). Κατά: εναντίον της. Οι στήλες υπέρ–κατά ταξινομούνται με τη διαφορά. '
            f'VAR: επεμβάσεις που άλλαξαν απόφαση{"" if allvar else " (μόνο σεζόν με καταγεγραμμένες επεμβάσεις VAR)"}.</p>')

def team_seasons(path, team, ms):
    ss = sorted({m["season"] for m in ms}, reverse=True)
    if len(ss) < 2: return ""
    tr = ""
    for s_ in ss:
        t = totals([m for m in ms if m["season"] == s_], team)
        var = f'{t["var_for"]}–{t["var_against"]}' if has(s_, "var") else "—"
        tr += (f'<tr><td><a href="{rel(path, "" if s_ == CUR else "sezon/" + s_ + "/")}">{s_}</a></td><td>{t["n"]}</td><td>{t["w"]}-{t["d"]}-{t["l"]}</td>'
               f'<td class="{cls(t["saldo"])}"><b>{sg(t["saldo"])}</b></td><td>{t["pen_for"]}–{t["pen_against"]}</td>'
               f'<td>{t["red_opp"]}–{t["red_own"]}</td><td>{t["yel_opp"]}–{t["yel"]}</td><td>{var}</td></tr>')
    note = '<p class="note">«—»: για αυτή τη σεζόν δεν έχουν καταγραφεί επεμβάσεις VAR.</p>' if any(not has(x, "var") for x in ss) else ""
    return (f'<h2>Ανά σεζόν</h2><div class="tablewrap"><table class="t"><tr><th>Σεζόν</th><th>Αγώνες</th><th>Ν-Ι-Η</th><th>Ισοζύγιο</th>'
            f'<th>Πέναλτι υπέρ–κατά</th><th>Κόκκινες υπέρ–κατά</th><th>Κίτρινες υπέρ–κατά</th><th>VAR υπέρ–κατά</th></tr>{tr}</table></div>{note}')

def team_ph(path, team):
    ph = [p for p in PH if team in (p["m"]["home"], p["m"]["away"])]
    if not ph: return ""
    plus, minus = team_errors(team, ph)
    return (f'<h2>Αμφισβητούμενες φάσεις</h2><p class="lead">Κατά την πλειοψηφία των τηλεκριτικών, η ομάδα <b class="pos">ωφελήθηκε</b> από {nf(plus)} '
            f'και <b class="neg">αδικήθηκε</b> από {nf(minus)} λάθος αποφάσεις.</p>{phase_cards(path, ph)}')

def ref_stats(lst):
    n = len(lst)
    pen = sum(m["pen_h"] + m["pen_a"] for m in lst); yel = sum(m["yel_h"] + m["yel_a"] for m in lst)
    red = sum(m["red_h"] + m["red_a"] for m in lst); var = sum(len(m["var_items"]) for m in lst)
    hw = sum(1 for m in lst if m["gh"] > m["ga"])
    fm = [m for m in lst if "foul" in m["filled"]]  # fouls: only matches where they were filled in (older seasons may lack them)
    foul = sum(m["foul_h"] + m["foul_a"] for m in fm)
    return {"n": n, "pen": pen, "yel": yel, "red": red, "var": var, "ppm": pen / n if n else 0, "ypm": yel / n if n else 0, "hwp": hw / n if n else 0,
            "fpm": foul / len(fm) if fm else None}

def refs_index(s=None):
    s = s or CUR
    path = "diaitites/" if s == CUR else f"diaitites/{s}/"
    ms = season_ms(s)
    hp = any(x["m"]["season"] == s for x in PH); hv = has(s, "var"); hf = has(s, "foul")
    by = defaultdict(list); byvar = defaultdict(list)
    for m in ms:
        if m["ref"]: by[m["ref"]].append(m)
        if m["var"]: byvar[m["var"]].append(m)
    lg = ref_stats(ms)
    errs = defaultdict(float)  # decisions judged wrong by the majority of τηλεκριτικοί in his matches as main referee
    for ph_ in PH:
        if ph_["m"]["season"] == s and ph_["m"].get("ref"):
            c = consensus(ph_)[0]
            if c in WRONG: errs[ph_["m"]["ref"]] += WEIGHT[c]
    people = set(by) | set(byvar)
    rows_ = sorted(people, key=lambda p: (-len(by.get(p, [])), -len(byvar.get(p, [])), p))
    tr = ""
    for p in rows_:
        s_ = ref_stats(by.get(p, []))
        vn = len(byvar.get(p, [])); vi = sum(len(m["var_items"]) for m in byvar.get(p, []))
        flag = f' <span class="pill">{esc(REFS[p]["assoc"])}</span>' if REFS.get(p, {}).get("foreign") else ""
        if s_["n"]:
            rc = (f'<td data-v="{s_["n"]}">{s_["n"]}</td>' + (f'<td data-v="{errs.get(p, 0)}">{nf(errs.get(p, 0))}</td>' if hp else "") + f'<td data-v="{s_["var"]}">{s_["var"] if hv else "—"}</td>'
                  f'<td data-v="{s_["ppm"]:.3f}">{s_["ppm"]:.2f}</td><td data-v="{s_["ypm"]:.3f}">{s_["ypm"]:.2f}</td>'
                  + ((f'<td data-v="{s_["fpm"]:.3f}">{s_["fpm"]:.1f}</td>' if s_["fpm"] is not None else '<td data-v="-1" class="nil">—</td>') if hf else "")
                  + f'<td data-v="{s_["red"]}">{s_["red"]}</td>')
        else:
            rc = '<td data-v="0">0</td>' + '<td data-v="-1" class="nil">—</td>' * (4 + hp + hf)
        vc = (f'<td class="vr" data-v="{vn}">{vn}</td><td class="vr" data-v="{vi}">{vi if hv else "—"}</td>' if vn
              else '<td class="vr" data-v="0">0</td><td class="vr nil" data-v="-1">—</td>')
        tr += f'<tr><td class="l">{ref_link(path, p)}{flag}</td>{rc}{vc}</tr>'
    extra = ("" if hp else f'<br>Για τη σεζόν {s} δεν έχει καταγραφεί ακόμα τηλεκριτική, γι\' αυτό δεν υπάρχει στήλη «Λάθη».') + \
            ("" if hv else f'<br>Για τη σεζόν {s} δεν έχουν καταγραφεί επεμβάσεις VAR («—»).')
    lathi = (f'Λάθη: αποφάσεις που η πλειοψηφία των τηλεκριτικών έκρινε λάθος (οι «εν μέρει λάθος» δεν μετράνε)· μετράνε μόνο οι <a href="{rel(path, "tilekritiki/")}">αμφισβητούμενες φάσεις</a> που καταγράφουμε. ' if hp else "")
    body = f"""<div class="headrow"><div><h1>Διαιτητές Super League {s}</h1>
<p class="lead">Μέσος όρος πρωταθλήματος: {lg["ppm"]:.2f} πέναλτι, {lg["ypm"]:.2f} κίτρινες{f' και {lg["fpm"]:.1f} φάουλ' if hf and lg["fpm"] is not None else ""} ανά αγώνα. Πάτησε μια στήλη για ταξινόμηση.</p></div>{season_switch(path, s, "diaitites/", "diaitites/{}/")}</div>
<div class="tablewrap"><table class="t sortable refs"><thead>
<tr class="grp"><th></th><th colspan="{5 + hp + hf}">Ως διαιτητής</th><th colspan="2" class="vr">Ως VAR</th></tr>
<tr><th class="l">Διαιτητής</th><th>Αγώνες</th>{"<th>Λάθη</th>" if hp else ""}<th>Επεμβ. VAR</th><th>Πέναλτι/αγ.</th><th>Κίτρινες/αγ.</th>{"<th>Φάουλ/αγ.</th>" if hf else ""}<th>Κόκκινες</th><th class="vr">Αγώνες</th><th class="vr">Επεμβ.</th></tr>
</thead><tbody>{tr}</tbody></table></div>
<p class="note"><b>Ως διαιτητής</b>, στους αγώνες που σφύριξε στο γήπεδο. {lathi}Επεμβ. VAR: αποφάσεις του που άλλαξαν μετά από επέμβαση του VAR.<br>
<b>Ως VAR</b>, στους αγώνες όπου ήταν στο δωμάτιο του VAR. Επεμβ. ως VAR: πόσες φορές η επέμβασή του άλλαξε την απόφαση του διαιτητή.{extra}</p>"""
    page(path, f"Διαιτητές Super League {s}: πέναλτι, κάρτες, VAR · refstats.gr",
         f"Στατιστικά κάθε διαιτητή της Super League {s}: αγώνες, λάθη κατά τους τηλεκριτικούς, επεμβάσεις VAR, πέναλτι και κάρτες ανά αγώνα, και τα στατιστικά του ως VAR.", body, "0.9" if s == CUR else "0.6")

def ref_ph(path, ref):
    ph = [x for x in PH if x["m"]["ref"] == ref]
    if not ph: return ""
    w = sum(1 for x in ph if consensus(x)[0] in WRONG)
    return (f'<h2>Αμφισβητούμενες φάσεις</h2><p class="lead">{len(ph)} φάσεις στους αγώνες του σχολιάστηκαν· η πλειοψηφία των τηλεκριτικών έκρινε λάθος τις {w}.</p>'
            f'{phase_cards(path, ph)}')

def ref_seasons(path, p, lst, asvar):
    ss = sorted({m["season"] for m in lst + asvar}, reverse=True)
    if len(ss) < 2: return ""
    tr = ""
    for s_ in ss:
        mine = [m for m in lst if m["season"] == s_]; st = ref_stats(mine); lg = ref_stats(season_ms(s_))
        nv = sum(1 for m in asvar if m["season"] == s_)
        fc = (f'<td><b>{st["fpm"]:.1f}</b> <span class="nil">/ {lg["fpm"]:.1f}</span></td>' if st["fpm"] is not None and lg["fpm"] is not None else '<td class="nil">—</td>')
        idx = "diaitites/" if s_ == CUR else f"diaitites/{s_}/"
        if mine:
            tr += (f'<tr><td><a href="{rel(path, idx)}">{s_}</a></td><td>{st["n"]}</td><td><b>{st["ppm"]:.2f}</b> <span class="nil">/ {lg["ppm"]:.2f}</span></td>'
                   f'<td><b>{st["ypm"]:.2f}</b> <span class="nil">/ {lg["ypm"]:.2f}</span></td>{fc}<td>{st["red"]}</td><td>{st["var"] if has(s_, "var") else "—"}</td><td class="vr">{nv}</td></tr>')
        else:
            tr += f'<tr><td><a href="{rel(path, idx)}">{s_}</a></td><td>0</td>{'<td class="nil">—</td>' * 5}<td class="vr">{nv}</td></tr>'
    return (f'<h2>Ανά σεζόν</h2><div class="tablewrap"><table class="t"><tr><th>Σεζόν</th><th>Αγώνες</th><th>Πέναλτι/αγ.</th><th>Κίτρινες/αγ.</th><th>Φάουλ/αγ.</th><th>Κόκκινες</th><th>Επεμβ. VAR</th><th class="vr">Ως VAR</th></tr>{tr}</table></div>'
            '<p class="note">Δίπλα σε κάθε μέσο όρο του διαιτητή, με γκρι, ο μέσος όρος του πρωταθλήματος την ίδια σεζόν.</p>')

def avg_line(st):
    """'0.30 πέναλτι, 4.62 κίτρινες και 26.1 φάουλ ανά αγώνα' (fouls only where recorded)"""
    f = f' και {st["fpm"]:.1f} φάουλ' if st["fpm"] is not None else ""
    return f'{st["ppm"]:.2f} πέναλτι{"," if f else " και"} {st["ypm"]:.2f} κίτρινες{f} ανά αγώνα'

def ref_page(p):
    path = f"diaitites/{REFS[p]['slug']}/"
    lst = [m for m in MATCHES if m["ref"] == p]
    asvar = [m for m in MATCHES if m["var"] == p]
    s = ref_stats(lst); lg = ref_stats(season_ms(CUR))
    info = REFS[p]["assoc"]
    head = f"""<p class="crumb"><a href="{rel(path, "diaitites/")}">Διαιτητές</a> / {esc(p)}</p>
<h1>{esc(p)}: στατιστικά διαιτητή</h1>
<p class="lead">{esc(("Ένωση/χώρα: " + info + ". ") if info else "")}{s["n"]} αγώνες ως κύριος διαιτητής, {len(asvar)} ως VAR{" (όλες οι σεζόν)" if len({m["season"] for m in lst + asvar}) > 1 else ""}.</p>"""
    blocks = [head]
    if lst:
        blocks.append(kpis([("Αγώνες", s["n"], ""), ("Πέναλτι / αγώνα", f'{s["ppm"]:.2f}', ""), ("Κίτρινες / αγώνα", f'{s["ypm"]:.2f}', ""),
                            *([("Φάουλ / αγώνα", f'{s["fpm"]:.1f}', "")] if s["fpm"] is not None else []), ("Κόκκινες", s["red"], ""), ("Επεμβάσεις VAR", s["var"], ""), ("Νίκες γηπεδούχου", f'{round(s["hwp"] * 100)}%', "")]))
        blocks.append(ref_seasons(path, p, lst, asvar) or f'<p class="note">Μέσος όρος πρωταθλήματος {lst[0]["season"]}: {avg_line(ref_stats(season_ms(lst[0]["season"])))}.</p>')
        teams = sorted({t for m in lst for t in (m["home"], m["away"])})
        items = sorted(((team_link(path, t), t, [m for m in lst if t in (m["home"], m["away"])]) for t in teams), key=lambda x: (-len(x[2]), x[1]))
        blocks.append(f"""<h2>Ανά ομάδα</h2>
<p class="lead">Πώς πήγε κάθε ομάδα στους αγώνες που σφύριξε. Πάτησε μια στήλη για ταξινόμηση.</p>
{perf_table("Ομάδα", items)}
{ref_ph(path, p)}{ann_block(path, [a for a in ANN if p in (a["m"]["ref"], a["m"]["var"])], title="Ανακοινώσεις ομάδων για τους αγώνες του")}
<h2>Φάσεις VAR στους αγώνες του</h2>{var_list(path, lst)}
<h2>Αγώνες</h2>{match_table(path, lst)}""")
    if asvar:
        mv = len({m["season"] for m in asvar}) > 1
        tr = "".join(f'<tr>{"<td>" + m["season"] + "</td>" if mv else ""}<td><a href="{rel(path, round_path(m))}">{m["round"]}</a></td><td class="l">{esc(m["home"])} – {esc(m["away"])}</td>'
                     f'<td class="l">{ref_link(path, m["ref"])}</td><td>{len(m["var_items"]) if has(m["season"], "var") else "—"}</td></tr>' for m in reversed(asvar))
        blocks.append(f'<h2>Ως VAR</h2><div class="tablewrap"><table class="t"><tr>{"<th>Σεζόν</th>" if mv else ""}<th>Αγ.</th><th class="l">Αγώνας</th><th class="l">Διαιτητής</th><th>Επεμβάσεις</th></tr>{tr}</table></div>')
    page(path, f"{p}: διαιτητής Super League, στατιστικά · refstats.gr",
         f"Ο διαιτητής {p} στη Super League: αγώνες, πέναλτι και κάρτες ανά αγώνα, επεμβάσεις VAR και ισοζύγιο κάθε ομάδας μαζί του.", body="\n".join(blocks), priority="0.7")

def other(m, t): return m["away"] if t == m["home"] else m["home"] if t == m["away"] else ""

def match_chips(m):
    """Short labelled chips: what the refereeing produced in this match, per team."""
    chips = []
    vpen = defaultdict(int); vred = defaultdict(int); vann = defaultdict(int)
    for v in m["var_items"]:
        t, b = v["type"], v["ben"]
        o = other(m, b)
        if t == "Δόθηκε πέναλτι":
            chips.append(("c-green", f"VAR: πέναλτι · {b}")); vpen[b] += 1
        elif t == "Ακυρώθηκε πέναλτι":
            chips.append(("c-teal", f"VAR: ακυρώθηκε πέναλτι · {o}"))
        elif t == "Δόθηκε κόκκινη":
            chips.append(("c-wine", f"VAR: κόκκινη · {o}")); vred[o] += 1
        elif t == "Ακυρώθηκε κόκκινη":
            chips.append(("c-wine2", f"VAR: ακυρώθηκε κόκκινη · {b}"))
        elif t == "Ακυρώθηκε γκολ":
            chips.append(("c-purple", f"VAR: ακυρώθηκε γκολ · {o}")); vann[o] += 1
        elif t == "Κατοχυρώθηκε γκολ":
            chips.append(("c-blue", f"VAR: κατοχυρώθηκε γκολ · {b}"))
        else:
            chips.append(("c-grey", f"VAR: {t}"))
    for side_, team in (("h", m["home"]), ("a", m["away"])):
        n = m["pen_" + side_] - vpen[team]
        if n > 0: chips.append(("c-orange", f"Πέναλτι{' ×' + str(n) if n > 1 else ''} · {team}"))
    for side_, team in (("h", m["home"]), ("a", m["away"])):
        n = m["red_" + side_] - vred[team]
        if n > 0: chips.append(("c-red", f"Κόκκινη{' ×' + str(n) if n > 1 else ''} · {team}"))
    for side_, team in (("h", m["home"]), ("a", m["away"])):
        n = m["ann_" + side_] - vann[team]
        if n > 0: chips.append(("c-lilac", ("Ακυρωθέν γκολ" if n == 1 else f"Ακυρωθέντα γκολ ×{n}") + f" · {team}"))
    return chips

def match_card(here, m, detail=False):
    chips = match_chips(m)
    ch = "".join(f'<i class="mc {c}">{esc(t)}</i>' for c, t in chips)
    y = m["yel_h"] + m["yel_a"]
    v = ""
    if detail:
        v = "".join(f'<div class="vx"><b>{esc(x["min"])}\'</b> {esc(x["type"])} · υπέρ {esc(x["ben"] or "—")}<span>{esc(x["desc"])}</span></div>' for x in m["var_items"])
    return (f'<article class="m{" busy" if len(chips) >= 3 else ""}"><div class="sc"><span class="h">{team_link(here, m["home"])}</span><b>{f'<a href="{match_href(here, m)}">{m["gh"]}–{m["ga"]}</a>' if here != match_path(m) else f'{m["gh"]}–{m["ga"]}'}</b><span class="a">{team_link(here, m["away"])}</span></div>'
            f'<div class="ref">{fdate(m["date"])} · Διαιτητής: {ref_link(here, m["ref"])} · VAR: {ref_link(here, m["var"])} · {y} κίτριν{"η" if y == 1 else "ες"}</div>'
            + (f'<div class="chips2">{ch}</div>' if ch else '') + f'{v}</article>')

def round_page(s, first):
    ms = [m for m in MATCHES if m["season"] == s and m["phase"] == first["phase"] and m["round"] == first["round"]]
    path = round_path(first)
    allr = rounds_of(season_ms(s)); i = [round_path(x) for x in allr].index(path)
    prev = f'<a href="{rel(path, round_path(allr[i-1]))}">← {round_label(allr[i-1])}</a>' if i > 0 else "<span></span>"
    nxt = f'<a href="{rel(path, round_path(allr[i+1]))}">{round_label(allr[i+1])} →</a>' if i < len(allr) - 1 else "<span></span>"
    cards = [match_card(path, m, detail=True) for m in ms]
    body = f"""<p class="crumb"><a href="{rel(path, "agonistiki/")}">Αγωνιστικές</a> / {s} / {round_label(first)}</p>
<h1>Η διαιτησία της {round_gen(first)} · Super League {s}</h1>
<p class="lead">Τι άφησε η διαιτησία σε κάθε αγώνα: πέναλτι, κόκκινες, ακυρωθέντα γκολ και επεμβάσεις VAR.</p>
<div class="matches">{"".join(cards)}</div>
<p class="note">Οι ετικέτες «VAR:» είναι αποφάσεις που άλλαξαν μετά από επέμβαση του VAR· οι υπόλοιπες δόθηκαν από τον διαιτητή στο γήπεδο. Είναι νούμερα, όχι κατηγορίες.</p>
{round_ph(path, ms)}{ann_block(path, [a for a in ANN if a["m"]["id"] in {m["id"] for m in ms}])}
<div class="pager">{prev}{nxt}</div>"""
    page(path, f"Διαιτησία {round_gen(first)} Super League {s} · refstats.gr",
         f"Οι διαιτητές της {round_gen(first)} της Super League {s}, τα πέναλτι, οι κάρτες και οι επεμβάσεις VAR αγώνα προς αγώνα.", body, "0.6")

def match_page(m):
    path = match_path(m)
    rp = round_path(m)
    ph = [p for p in PH if p["m"]["id"] == m["id"]]
    an = [a for a in ANN if a["m"]["id"] == m["id"]]
    H, A = m["home"], m["away"]
    def row(lab, k):  # a column left empty in the sheet (older seasons) is not shown as 0
        if (k == "var" and not has(m["season"], "var")) or (k in ("foul", "ann", "red") and k not in m["filled"]): return ""
        return f'<tr><td class="l">{lab}</td><td>{m[k + "_h"]}</td><td>{m[k + "_a"]}</td></tr>'
    stats = (f'<div class="tablewrap"><table class="t mstat"><tr><th class="l"></th><th>{esc(short(H))}</th><th>{esc(short(A))}</th></tr>'
             + row("Πέναλτι", "pen") + row("Κίτρινες", "yel") + row("Κόκκινες", "red") + row("Φάουλ", "foul") + row("Ακυρωθέντα γκολ", "ann") + row("Επεμβάσεις VAR υπέρ", "var")
             + '</table></div>')
    rs = ref_stats([x for x in MATCHES if x["ref"] == m["ref"] and x["season"] == m["season"]]) if m["ref"] else None
    art = "Η" if is_fem(m["ref"]) else "Ο"
    refline = (f'<p class="note">{art} {ref_link(path, m["ref"])} στη σεζόν {esc(m["season"])}: {rs["n"]} αγώνες ως κύριος διαιτητής, '
               f'{rs["ppm"]:.2f}'.replace(".", ",") + (f' πέναλτι, {rs["ypm"]:.1f}'.replace(".", ",") + ' κίτρινες και ' + f'{rs["fpm"]:.1f}'.replace(".", ",") + ' φάουλ ανά αγώνα.</p>'
                if rs and rs["n"] and rs["fpm"] is not None else f' πέναλτι και {rs["ypm"]:.1f}'.replace(".", ",") + ' κίτρινες ανά αγώνα.</p>')) if rs and rs["n"] else ""
    others = [x for x in MATCHES if x["season"] == m["season"] and x["phase"] == m["phase"] and x["round"] == m["round"] and x["id"] != m["id"]]
    ol = " · ".join(f'<a href="{match_href(path, x)}">{esc(x["home"])}–{esc(x["away"])} {x["gh"]}–{x["ga"]}</a>' for x in others)
    w = sum(1 for p in ph if consensus(p)[0] in WRONG)
    phs = (f'<h2>Αμφισβητούμενες φάσεις: τι είπαν οι τηλεκριτικοί</h2>{phase_cards(path, ph, newest_first=False, show_head=False)}') if ph else ""
    anl = ann_block(path, an, show_match=False)
    # Breadcrumbs only: these are analysis pages about past matches, not event listings,
    # so Event/SportsEvent markup would be judged against Google's event (ticketing) requirements.
    ld = json.dumps({"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [
        {"@type": "ListItem", "position": 1, "name": "Αγωνιστικές", "item": SITE + "/agonistiki/"},
        {"@type": "ListItem", "position": 2, "name": f"{round_label(m).capitalize()} {m['season']}", "item": SITE + "/" + rp},
        {"@type": "ListItem", "position": 3, "name": f"{H}–{A}", "item": SITE + "/" + path}]}, ensure_ascii=False)
    body = f"""<p class="crumb"><a href="{rel(path, "agonistiki/")}">Αγωνιστικές</a> / <a href="{rel(path, rp)}">{round_label(m)} {esc(m["season"])}</a> / {esc(H)}–{esc(A)}</p>
<h1>{esc(H)}–{esc(A)} {m["gh"]}–{m["ga"]}: η διαιτησία του αγώνα</h1>
<p class="lead">{round_label(m).capitalize()} Super League {esc(m["season"])} · {fdate(m["date"])} · Διαιτητής: {ref_link(path, m["ref"])}{" · VAR: " + ref_link(path, m["var"]) if m["var"] else ""}{f" · {len(ph)} αμφισβητούμεν{'η' if len(ph) == 1 else 'ες'} φάσ{'η' if len(ph) == 1 else 'εις'}" if ph else ""}.</p>
<div class="matches one">{match_card(path, m, detail=True)}</div>
<h2>Τα νούμερα του αγώνα</h2>
{stats}
{refline}
{phs}
{anl}
{f'<h2>Οι άλλοι αγώνες της {round_gen(m)}</h2><p class="roundlinks2">{ol}</p>' if ol else ""}
<script type="application/ld+json">{ld}</script>"""
    pens = m["pen_h"] + m["pen_a"]; reds = m["red_h"] + m["red_a"]
    desc = (f"Η διαιτησία στο {H}–{A} {m['gh']}–{m['ga']} ({round_label(m)}, Super League {m['season']}): διαιτητής {m['ref'] or '—'}"
            + (f", VAR {m['var']}" if m["var"] else "") + f", {pens} πέναλτι, {reds} κόκκιν{'η' if reds == 1 else 'ες'}"
            + (f", {len(ph)} αμφισβητούμενες φάσεις και τι είπαν οι τηλεκριτικοί" if ph else "") + ".")
    title = (f"{H}–{A} {m['gh']}–{m['ga']}: διαιτησία" + (", φάσεις και τηλεκριτική" if ph else ", πέναλτι και VAR")
             + f" ({round_label(m)} {m['season']}) · refstats.gr")
    page(path, title, desc, body, "0.7" if ph else "0.5")

def round_ph(path, ms):
    ids = {m["id"] for m in ms}
    ph = [p for p in PH if p["m"]["id"] in ids]
    if not ph: return ""
    return f'<h2>Αμφισβητούμενες φάσεις: τι είπαν οι τηλεκριτικοί</h2>{phase_cards(path, ph, newest_first=False)}'

def rounds_index():
    path = "agonistiki/"
    latest = ""
    if CUR and season_ms(CUR):
        last = rounds_of(season_ms(CUR))[-1]
        ms = [m for m in MATCHES if m["season"] == CUR and m["phase"] == last["phase"] and m["round"] == last["round"]]
        latest = (f'<div class="headrow"><div><h2 style="margin-top:6px">Τελευταία αγωνιστική: {last["round"]}η{"" if last["phase"] == "Κανονική" else " (" + last["phase"] + ")"}</h2>'
                  f'<p class="lead">Super League {CUR} · τι άφησε η διαιτησία, αγώνα προς αγώνα. <a href="{rel(path, round_path(last))}">Λεπτομέρειες και φάσεις VAR →</a></p></div></div>'
                  f'<div class="matches two">{"".join(match_card(path, m) for m in ms)}</div>'
                  '<p class="note">Οι ετικέτες «VAR:» είναι αποφάσεις που άλλαξαν μετά από επέμβαση του VAR. Είναι νούμερα, όχι κατηγορίες.</p>')
    parts = []
    for s_ in SEASONS:
        rs = rounds_of(season_ms(s_)); groups = {}
        for m in rs: groups.setdefault(m["phase"], []).append(m)
        multi = len(groups) > 1
        rows = "".join((f'<div class="rgroup"><span class="rphase">{esc(ph)}</span>' if multi else '<div class="rgroup">')
                       + f'<div class="roundlinks">{"".join(f"""<a href="{rel(path, round_path(m))}">{m["round"]}</a>""" for m in ms_)}</div></div>'
                       for ph, ms_ in groups.items())
        if s_ == CUR:
            parts.append(f'<h3>Σεζόν {s_}</h3>{rows}')
        else:  # past seasons stay folded: one line until opened
            parts.append(f'<details class="oldseason"><summary>Σεζόν {s_} <span>· {len(rs)} αγωνιστικές</span></summary>{rows}</details>')
    page(path, "Αγωνιστικές Super League: διαιτητές και VAR · refstats.gr",
         "Η τελευταία αγωνιστική της Super League και όλες οι προηγούμενες, με τους διαιτητές, τα πέναλτι, τις κόκκινες και τις επεμβάσεις VAR κάθε αγώνα.",
         "<h1>Αγωνιστικές</h1>" + (f'<p class="lead"><a href="{rel(path, "orismoi/")}">Οι ορισμοί της επόμενης αγωνιστικής →</a></p>' if upcoming()[0] else "") + latest + '<h2 style="margin-top:34px">Όλες οι αγωνιστικές</h2>' + "".join(parts), "0.7")

# ---------------------------------------------------------------- ορισμοί επόμενης αγωνιστικής
def upcoming():
    """The next round: earliest round of the current season whose matches are in the sheet with a referee but not yet completed."""
    up = [m for mid, m in ALLM.items() if mid not in BYID and m["season"] == CUR and m.get("ref")]
    if not up: return None, []
    first = min(up, key=lambda m: (PHASE_ORDER.get(m["phase"], 9), m["round"]))
    ms = [m for m in up if m["phase"] == first["phase"] and m["round"] == first["round"]]
    ms.sort(key=lambda m: (m["date"] or datetime.max, m["home"]))
    return first, ms
def plink(here, p):
    pages = {x for m in MATCHES for x in (m["ref"], m["var"]) if x}
    return ref_link(here, p) if p in pages else esc(p or "—")
def tlink(here, t):
    return team_link(here, t) if any(t in (m["home"], m["away"]) for m in MATCHES) else esc(t)
def with_ref(ref, team):
    """Team's record in matches refereed by `ref` (all seasons in the data)."""
    ms = [m for m in MATCHES if m["ref"] == ref and team in (m["home"], m["away"])]
    w = d = l = pf = pa = rf = ra = 0
    for m in ms:
        h = m["home"] == team
        gf, ga = (m["gh"], m["ga"]) if h else (m["ga"], m["gh"])
        w += gf > ga; d += gf == ga; l += gf < ga
        pf += m["pen_h"] if h else m["pen_a"]; pa += m["pen_a"] if h else m["pen_h"]
        rf += m["red_a"] if h else m["red_h"]; ra += m["red_h"] if h else m["red_a"]
    return {"n": len(ms), "w": w, "d": d, "l": l, "pf": pf, "pa": pa, "rf": rf, "ra": ra}
def acc_surname(name, fem=False):
    """Accusative of the surname: Φωτιάς→Φωτιά, Τσακαλίδης→Τσακαλίδη, Παπαδόπουλος→Παπαδόπουλο.
    Female surnames (Αντωνίου) and foreign ones without final -ς (Γιαμπλόνσκι) stay as they are."""
    sn = name.split()[-1]
    return sn[:-1] if not fem and sn.endswith("ς") else sn
def is_fem(name): return bool(name) and name.split()[0][-1:] in "αηάήωώ"  # Ελένη, Ανδρομάχη, Ζωή
def orismos_card(here, m):
    ref, var = m["ref"], m.get("var", "")
    fem = is_fem(ref); tou = "της" if fem else "του"
    cur = ref_stats([x for x in MATCHES if x["ref"] == ref and x["season"] == m["season"]])
    allm = ref_stats([x for x in MATCHES if x["ref"] == ref])
    wrong = [p for p in PH if p["m"]["ref"] == ref and consensus(p)[0] in WRONG]
    def num(x): return f"{x:.2f}".rstrip("0").rstrip(".").replace(".", ",")
    if cur["n"]:
        st = (f'<div class="os-k"><span><b>{cur["n"]}</b>αγώνες φέτος</span><span><b>{num(cur["ppm"])}</b>πέναλτι/αγ.</span>'
              f'<span><b>{num(cur["ypm"])}</b>κίτρινες/αγ.</span>' + (f'<span><b>{cur["fpm"]:.1f}'.replace(".", ",") + '</b>φάουλ/αγ.</span>' if cur["fpm"] is not None else "") + f'<span><b>{cur["red"]}</b>κόκκινες</span><span><b>{cur["var"]}</b>VAR που άλλαξαν απόφαση</span></div>')
    else:
        st = f'<p class="note">Πρώτος αγώνας {tou} ως κύριος διαιτητής φέτος.</p>'
    hist = []
    for t in (m["home"], m["away"]):
        r = with_ref(ref, t)
        if r["n"]:
            hist.append(f'<tr><td class="l">{tlink(here, t)}</td><td>{r["n"]}</td><td>{r["w"]}-{r["d"]}-{r["l"]}</td><td>{r["pf"]}–{r["pa"]}</td><td>{r["rf"]}–{r["ra"]}</td></tr>')
        else:
            hist.append(f'<tr><td class="l">{tlink(here, t)}</td><td colspan="4" class="few">πρώτη φορά μαζί {tou} στα δεδομένα μας</td></tr>')
    ht = ('<div class="tablewrap"><table class="t os-h"><tr><th class="l">Με ' + ("την " if fem else "τον ") + esc(acc_surname(ref, fem)) + '</th><th>Αγ.</th><th>Ν-Ι-Η</th><th>Πέναλτι υπέρ–κατά</th><th>Κόκκινες υπέρ–κατά</th></tr>'
          + "".join(hist) + '</table></div>')
    wl = f'<p class="note">Στους αγώνες {tou}, η πλειοψηφία των τηλεκριτικών έχει κρίνει λάθος <b>{len(wrong)}</b> {"απόφαση" if len(wrong) == 1 else "αποφάσεις"}.</p>' if PH and allm["n"] else ""
    when = fdate(m["date"]) + (f' · {esc(m.get("time", ""))}' if m.get("time") else "")
    return (f'<article class="os"><div class="os-t"><b>{esc(m["home"])}–{esc(m["away"])}</b><span>{when}</span></div>'
            f'<div class="os-r">Διαιτητής: <b>{plink(here, ref)}</b>{" · VAR: " + plink(here, var) if var else ""}</div>'
            f'{st}{ht}{wl}</article>')
def orismoi_page():
    path = "orismoi/"
    first, ms = upcoming()
    if first:
        lab = round_gen(first)
        body = f"""<h1>Οι ορισμοί της {lab}</h1>
<p class="lead">Ποιος σφυρίζει κάθε αγώνα της {lab} της Super League {esc(CUR)}, τα φετινά στατιστικά του και πώς τα έχουν πάει οι δύο ομάδες μαζί του.</p>
<div class="oss">{"".join(orismos_card(path, m) for m in ms)}</div>
<p class="note">Ν-Ι-Η από την πλευρά κάθε ομάδας. Πέναλτι και κόκκινες υπέρ–κατά της ομάδας, σε όλους τους αγώνες με αυτόν τον διαιτητή που έχουμε καταγράψει. Δες τη <a href="{rel(path, "methodologia/")}">μεθοδολογία</a>.</p>"""
        title = f"Ορισμοί διαιτητών {lab} Super League {CUR}: ποιος σφυρίζει και τα στατιστικά του · refstats.gr"
        desc = f"Οι διαιτητές και οι VAR της {lab} της Super League {CUR}: " + "; ".join(f"{m['home']}–{m['away']}: {m['ref']}" for m in ms[:4]) + ". Πέναλτι, κάρτες και ιστορικό με κάθε ομάδα."
    else:
        body = f"""<h1>Οι ορισμοί της επόμενης αγωνιστικής</h1>
<p class="lead">Οι ορισμοί των διαιτητών της επόμενης αγωνιστικής της Super League θα εμφανιστούν εδώ μόλις ανακοινωθούν, με τα στατιστικά κάθε διαιτητή και το ιστορικό του με τις δύο ομάδες.</p>
<p><a href="{rel(path, "diaitites/")}">Όλοι οι διαιτητές και τα στατιστικά τους →</a></p>"""
        title = "Ορισμοί διαιτητών Super League: ποιος σφυρίζει την επόμενη αγωνιστική · refstats.gr"
        desc = "Οι ορισμοί των διαιτητών της επόμενης αγωνιστικής της Super League, με πέναλτι, κάρτες και ιστορικό με κάθε ομάδα."
    page(path, title, desc, body, "0.8")
def orismoi_teaser(here):
    first, ms = upcoming()
    if not first: return ""
    rows = "".join(f'<li><b>{esc(m["home"])}–{esc(m["away"])}</b> · {esc(m["ref"])}</li>' for m in ms)
    return (f'<div class="os-teaser"><h2 class="podh"><span>Οι ορισμοί της {round_gen(first)}</span></h2><ul>{rows}</ul>'
            f'<p><a href="{rel(here, "orismoi/")}">Τα στατιστικά κάθε διαιτητή και το ιστορικό του με τις ομάδες →</a></p></div>')

VSYM = {"Σωστή": ("✓", "ok"), "Λάθος": ("✗", "bad"), "Εν μέρει": ("½", "part"), "Οριακή": ("≈", "mid")}
def ph_anchor(p): return "f-" + slugify(p["code"])
def ph_where(here, p):
    m = p["m"]; rp = round_path(m)
    label = f'{esc(m["home"])}–{esc(m["away"])} {esc(p["min"])}\''
    return f'<a href="{match_href(here, m, ph_anchor(p))}">{label}</a>' if (rp in ROUNDPATHS or match_path(m) in MATCHPATHS) else label
def cons_cell(p):
    c, ok, bad = consensus(p)
    if not c: return '<td class="cons nil">—</td>'
    k = {"Σωστή": "ok", "Λάθος": "bad"}.get(c, "mid")
    return f'<td class="cons {k}"><b>{c}</b> <span>({ok}–{bad})</span></td>' if c != "Ισοψηφία" else f'<td class="cons mid"><b>Ισοψηφία</b> <span>({ok}–{bad})</span></td>'
def side_of(p, o):
    pr = protester(p)
    if o["v"] == "Οριακή": return "≈ οριακή", "mid"
    if o["v"] == "Σωστή": return "Διαιτητής", "ref"
    if o["v"] == "Εν μέρει": return ((short(pr) + " εν μέρει") if pr else "Εν μέρει"), "tmp"
    return (short(pr), "tm") if pr else ("Λάθος", "tm")
def poll_box(p, pr):
    if not (POLL and pr): return ""
    t = esc(short(pr))
    return (f'<div class="poll" data-api="{esc(POLL)}" data-id="{ph_anchor(p)}" data-team="{t}"><span class="pq">Εσύ τι λες;</span>'
            f'<button type="button" data-s="t">Με {t}</button><button type="button" data-s="r">Με διαιτητή</button><div class="pres" hidden></div></div>')
def phase_card(here, p):
    pr = protester(p)
    c, ok, bad = consensus(p)
    tele = [(n, o) for n, o in p["ops"].items() if is_tele(n)]
    jour = [(n, o) for n, o in p["ops"].items() if not is_tele(n)]
    order = {x["name"]: i for i, x in enumerate(CRITICS)}
    chips = "".join(f'<a class="cc {side_of(p, o)[1]}{"" if is_tele(n) else " j"}" href="{rel(here, "tilekritiki/" + CRIT[n]["slug"] + "/")}"><span>{esc(n)}</span><b>{esc(side_of(p, o)[0])}</b></a>'
                    for n, o in sorted(tele, key=lambda x: order.get(x[0], 99)) + sorted(jour, key=lambda x: order.get(x[0], 99)))
    if c:
        part = parts(p); full = bad - part; tot = ok + bad
        k = {"Σωστή": "ok", "Λάθος": "bad", "Εν μέρει": "part"}.get(c, "mid")
        word = {"Σωστή": "Σωστή απόφαση", "Λάθος": "Λάθος απόφαση", "Εν μέρει": "Εν μέρει λάθος", "Ισοψηφία": "Ισοψηφία", "Μία γνώμη": "Μία μόνο γνώμη"}[c]
        if c == "Μία γνώμη": k = "one"
        tn = esc(short(pr) if pr else "την ομάδα")
        txt = f'<b>{full}</b> με {tn}' + (f' · <b>{part}</b> εν μέρει' if part else "") + f' · <b>{ok}</b> με τον διαιτητή'
        bar = (f'<div class="pc-v"><div class="vb" role="img" aria-label="{full} με {esc(pr or "την ομάδα")}, {part} εν μέρει, {ok} με τον διαιτητή">'
               f'<i class="t" style="width:{100 * full / tot:.0f}%"></i><i class="p" style="width:{100 * part / tot:.0f}%"></i><i class="r" style="width:{100 * ok / tot:.0f}%"></i></div>'
               f'<span>{txt}</span><em class="{k}">{word}</em></div>')
    else:
        bar = '<div class="pc-v"><span>Δεν έχουν τοποθετηθεί τηλεκριτικοί</span></div>'
    items = []
    for cr in CRITICS:
        o = p["ops"].get(cr["name"])
        if not o: continue
        lab, k = side_of(p, o)
        src = f' <a href="{esc(o["src"])}" rel="nofollow noopener" target="_blank">πηγή</a>' if o["src"].startswith("http") else ""
        should = f' Έπρεπε: {esc(o["should"])}.' if o["should"] and o["v"] != "Σωστή" else ""
        items.append(f'<li><b>{esc(cr["name"])}</b>{" <small>δημοσιογράφος</small>" if not is_tele(cr["name"]) else ""} <span class="cc {k} mini"><b>{esc(lab)}</b></span>'
                     f'{"<br>" + esc(o["why"]) if o["why"] else ""}{should}{src}</li>')
    vid = f'<p class="note"><a href="{esc(p["video"])}" rel="nofollow noopener" target="_blank">Δες τη φάση</a></p>' if p["video"].startswith("http") else ""
    desc = f'<p class="pc-x">{esc(p["desc"])}</p>' if p["desc"] else ""
    return (f'<article class="pc" id="{ph_anchor(p)}"><div class="pc-h"><b>{esc(p["min"])}\'</b> {esc(p["cat"])}{" <span class=\"pill\">VAR</span>" if p["var"] else ""}</div>'
            f'<div class="pc-d">Διαμαρτυρήθηκε: <b>{esc(pr or "—")}</b><br>Απόφαση: {esc(p["dec"])}</div>'
            f'{bar}{poll_box(p, pr)}'
            f'<details><summary>Τι είπε ο καθένας ({len(items)})</summary>{desc}<ul class="ops">{"".join(items)}</ul>{vid}</details></article>')
def is_hot(mid):
    ps = [p for p in PH if p["m"]["id"] == mid]
    return len(ps) >= 3 or sum(len(p["ops"]) for p in ps) >= 10
def phase_cards(here, phases, newest_first=True, head="h3", howto=True, show_head=True):
    groups, seen = {}, []
    for p in phases:
        mid = p["m"]["id"]
        if mid not in groups: groups[mid] = []; seen.append(mid)
        groups[mid].append(p)
    if newest_first: seen = list(reversed(seen))
    seen.sort(key=lambda mid: (not is_hot(mid), -len(groups[mid])))  # stable: hot and busiest first
    out = []
    for mid in seen:
        ps = sorted(groups[mid], key=lambda p: minute_key({"min": p["min"]}))
        m = ps[0]["m"]; bm = BYID.get(mid)
        score = f' {bm["gh"]}–{bm["ga"]}' if bm else ""
        rp = round_path(m)
        title = f'{esc(m["home"])}–{esc(m["away"])}{score}'
        if here != match_path(m) and (match_path(m) in MATCHPATHS or rp in ROUNDPATHS): title = f'<a href="{match_href(here, m)}">{title}</a>'
        if is_hot(mid): title += ' <span class="hot" title="Από τα πιο πολυσυζητημένα: τουλάχιστον 3 αμφισβητούμενες φάσεις ή 10 γνώμες σχολιαστών">HOT</span>'
        sub = f'{round_label(m)} · Διαιτητής: {ref_link(here, m["ref"])}' if m.get("ref") else round_label(m)
        an = [a for a in ANN if a["m"]["id"] == mid]
        anl = ('<p class="an-flag">Επίσημη ανακοίνωση: ' + ", ".join(f'<a href="{rel(here, "tilekritiki/anakoinoseis/")}">{esc(a["team"])}</a>' for a in an) + '</p>') if an else ""
        hd = f'<{head}>{title}</{head}><p class="note">{sub}</p>{anl}' if show_head else ""
        out.append(f'<section class="pm">{hd}<div class="pcs">{"".join(phase_card(here, p) for p in ps)}</div></section>')
    return "".join(out) + (HOWTO if howto else "")
HOWTO = ('<details class="howto"><summary>Πώς διαβάζεται</summary><p>Σε κάθε φάση φαίνεται ποια ομάδα διαμαρτυρήθηκε και τι αποφάσισε ο διαιτητής. '
         'Κάθε σχολιαστής πηγαίνει είτε με τον <b>διαιτητή</b> (έκρινε την απόφαση σωστή) είτε με την <b>ομάδα</b> που διαμαρτυρήθηκε (την έκρινε λάθος) ή «εν μέρει» με την ομάδα, όταν ο διαιτητής έκανε λάθος αλλά μικρότερο από όσο καταγγέλλει η ομάδα. '
         'Η μπάρα και το συμπέρασμα μετρούν μόνο τους τηλεκριτικούς και χρειάζονται τουλάχιστον δύο γνώμες. Οι δημοσιογράφοι φαίνονται με πιο αχνό χρώμα και δεν μετρούν.</p></details>')
def phase_table(here, phases):
    cols = [c for c in CRITICS if any(c["name"] in p["ops"] for p in phases)]
    tele = [c for c in cols if c["kind"] != "Δημοσιογράφος"]; jour = [c for c in cols if c["kind"] == "Δημοσιογράφος"]
    g = (f'<tr class="grp"><th colspan="4"></th>' + (f'<th colspan="{len(tele)}">Τηλεκριτικοί</th>' if tele else "")
         + (f'<th colspan="{len(jour)}" class="j">Δημοσιογράφοι</th>' if jour else "") + '</tr>')
    hh = ('<tr><th class="l">Φάση</th><th class="l">Διαμαρτυρήθηκε</th><th class="l">Απόφαση</th><th>Κατά τους τηλεκριτικούς</th>' + "".join(f'<th class="cn"><a href="{rel(here, "tilekritiki/" + c["slug"] + "/")}">{esc(c["name"])}</a></th>' for c in tele)
          + "".join(f'<th class="cn j"><a href="{rel(here, "tilekritiki/" + c["slug"] + "/")}">{esc(c["name"])}</a></th>' for c in jour) + '</tr>')
    rws = []
    for p in phases:
        cells = []
        for c in tele + jour:
            o = p["ops"].get(c["name"]); j = " j" if c["kind"] == "Δημοσιογράφος" else ""
            if o:
                pr = protester(p)
                if o["v"] == "Οριακή": lab, k = "≈", "mid"
                elif o["v"] == "Σωστή" or not pr: lab, k = ("Διαιτητής", "ref") if o["v"] == "Σωστή" else ("✗", "bad")
                else: lab, k = short(pr), "tm"
                tip = o["v"] + (f' · έπρεπε: {o["should"]}' if o["should"] else "") + (f' · {o["why"]}' if o["why"] else "")
                cells.append(f'<td class="v {k}{j}" title="{esc(tip)}">{esc(lab)}</td>')
            else:
                cells.append(f'<td class="v nil{j}">·</td>')
        dec = esc(p["dec"]) + (' <span class="pill">VAR</span>' if p["var"] else "")
        rws.append(f'<tr><td class="l">{ph_where(here, p)}<span class="sub">{esc(p["cat"])}</span></td><td class="l"><b>{esc(protester(p) or "—")}</b></td><td class="l">{dec}</td>{cons_cell(p)}{"".join(cells)}</tr>')
    return (f'<div class="tablewrap"><table class="t ph">{g}{hh}{"".join(rws)}</table></div>'
            '<p class="note">Σε κάθε κελί, με ποιον πήγε ο σχολιαστής: «Διαιτητής» αν έκρινε την απόφαση σωστή, η ομάδα που διαμαρτυρήθηκε αν την έκρινε λάθος. ≈ οριακή · · δεν τοποθετήθηκε. Η στήλη «Κατά τους τηλεκριτικούς» είναι η πλειοψηφία μόνο των τηλεκριτικών (σωστή–λάθος). Πέρασε τον δείκτη πάνω από ένα κελί για την αιτιολογία.</p>')
def phase_details(here, phases):
    out = []
    for p in phases:
        m = p["m"]
        items = []
        for c in CRITICS:
            o = p["ops"].get(c["name"])
            if not o: continue
            sym, k = VSYM[o["v"]]
            src = f' · <a href="{esc(o["src"])}" rel="nofollow noopener" target="_blank">πηγή</a>' if o["src"].startswith("http") else ""
            items.append(f'<li><span class="vs {k}">{sym} {o["v"]}</span> <a href="{rel(here, "tilekritiki/" + c["slug"] + "/")}"><b>{esc(c["name"])}</b></a>'
                         f'{" (" + esc(c["kind"].lower()) + ")" if c["kind"] == "Δημοσιογράφος" else ""}{": " + esc(o["why"]) if o["why"] else ""}'
                         f'{" Έπρεπε: " + esc(o["should"]) + "." if o["should"] and o["v"] != "Σωστή" else ""}{src}</li>')
        vid = f' · <a href="{esc(p["video"])}" rel="nofollow noopener" target="_blank">βίντεο</a>' if p["video"].startswith("http") else ""
        out.append(f'<div class="phx" id="{ph_anchor(p)}"><h3>{esc(m["home"])}–{esc(m["away"])} {esc(p["min"])}\': {esc(p["cat"])}</h3>'
                   f'<p class="note">Απόφαση: {esc(p["dec"])}{" (μετά από VAR)" if p["var"] else ""}{" · ωφελήθηκε: " + esc(p["ben"]) if p["ben"] else ""}{vid}</p>'
                   f'{"<p>" + esc(p["desc"]) + "</p>" if p["desc"] else ""}<ul class="ops">{"".join(items)}</ul></div>')
    return "".join(out)
def team_errors(team, phases):
    plus = minus = 0
    for p in phases:
        c, _, _ = consensus(p)
        if c in WRONG and p["ben"]:
            if p["ben"] == team: plus += WEIGHT[c]
            elif team in (p["m"]["home"], p["m"]["away"]): minus += WEIGHT[c]
    return plus, minus
def _pct(x): return f"{round(100 * x)}%"
def _diff(a, b):
    if a is None or b is None: return None
    return round(100 * (a - b))
def _dcell(d):
    if d is None: return '<td>—</td>'
    k = "up" if d >= 10 else "dn" if d <= -10 else ""
    return f'<td class="dd {k}"><b>{"+" if d > 0 else "−" if d < 0 else ""}{abs(d)}</b></td>'
def sides(cname, team):
    """Phases where `team` protested and the critic gave a verdict: (with the team, partly with the team, with the referee)."""
    t = pt = r = 0
    for p in PH:
        o = p["ops"].get(cname)
        if not o or protester(p) != team: continue
        if o["v"] == "Λάθος": t += 1
        elif o["v"] == "Εν μέρει": pt += 1
        elif o["v"] == "Σωστή": r += 1
    return t, pt, r
def half(x):
    w = int(x)
    return (str(w) if w else "") + "½" if x - w else str(w)
def sides_table(cname):
    rows = []
    for team in lean_teams():
        t, pt, r = sides(cname, team)
        if t + pt + r == 0: continue
        tc = f'{t}' + (f' <small>+{pt} εν μέρει</small>' if pt else "")
        rows.append(f'<tr><td class="l">{esc(team)}</td><td>{t + pt + r}</td><td class="sd-t">{tc}</td><td class="sd-r">{r}</td></tr>')
    if not rows: return '<p class="note">Δεν έχει κρίνει ακόμα φάση όπου διαμαρτυρήθηκε κάποια ομάδα.</p>'
    return ('<div class="tablewrap"><table class="t sides"><tr><th class="l">Ομάδα</th><th>Φάσεις</th><th>Με την ομάδα</th><th><span class="lg">Με τον διαιτητή</span><span class="sm">Με διαιτητή</span></th></tr>'
            + "".join(rows) + '</table></div>')
def sides_map(here):
    teams = [t for t in lean_teams() if any(sum(sides(c["name"], t)) for c in CRITICS)]
    if not teams: return ""
    def grid(group, label):
        hh = f'<tr><th class="l">{label}</th>' + "".join(f'<th title="{esc(t)}">{esc(short(t))}</th>' for t in teams) + '</tr>'
        return f'<div class="tablewrap"><table class="t hmap">{hh}{rows(group)}</table></div>'
    def rows(group):
      tr = ""
      for c in group:
        cells = ""
        for t in teams:
            a, pt, r = sides(c["name"], t)
            if a + pt + r == 0:
                cells += '<td class="hm nil">·</td>'; continue
            team = a  # «εν μέρει» is neutral: shown in the tooltip, not counted
            k = "up" if team > r else "dn" if r > team else ""
            tip = f'{t}: δικαίωσε την ομάδα {a}' + (f' (+{pt} εν μέρει)' if pt else "") + f', τον διαιτητή {r}'
            cells += f'<td class="hm sm {k}" title="{esc(tip)}"><b>{team}</b>–{r}</td>'
        if any(sum(sides(c["name"], t)) for t in teams):
            tr += f'<tr><td class="l"><a href="{rel(here, "tilekritiki/" + c["slug"] + "/")}">{esc(c["name"])}</a></td>{cells}</tr>'
      return tr
    tele = [c for c in CRITICS if c["kind"] != "Δημοσιογράφος"]; jour = [c for c in CRITICS if c["kind"] == "Δημοσιογράφος"]
    jt = rows(jour)
    return (f'<h2>Ποιον δικαιώνει κάθε σχολιαστής</h2><p class="lead">Όταν διαμαρτυρήθηκε μια ομάδα: πόσες φορές ο σχολιαστής έδωσε δίκιο στην ομάδα και πόσες στον διαιτητή.</p>'
            + grid(tele, "Τηλεκριτικοί")
            + (f'<details class="rd"><summary><b>Δημοσιογράφοι</b><span>{jt.count("<tr>")} σχολιαστές</span></summary>{grid(jour, "Δημοσιογράφοι")}</details>' if jt else "")
            + f'<p class="note">Σε κάθε κελί: <b>ομάδα</b>–διαιτητής. Οι κρίσεις «εν μέρει» είναι ουδέτερες και δεν μετράνε. Κίτρινο: έδωσε δίκιο στην ομάδα πιο συχνά· γκρι: στον διαιτητή. · σημαίνει ότι δεν έχει κρίνει φάση της ομάδας.</p>')
def critic_page(c):
    path = f'tilekritiki/{c["slug"]}/'
    mine = [p for p in PH if c["name"] in p["ops"]]
    n = len(mine); cnt = {k: sum(1 for p in mine if p["ops"][c["name"]]["v"] == k) for k in VSYM}
    agree = [p for p in mine if consensus(p)[0] in DECISIVE and p["ops"][c["name"]]["v"] in DECISIVE]
    ag = sum(1 for p in agree if p["ops"][c["name"]]["v"] == consensus(p)[0])
    pc = lambda x: f"{round(100 * x / n)}%" if n else "—"
    k = kpis([("Φάσεις", n, ""), ("Σωστή απόφαση", pc(cnt["Σωστή"]), ""), ("Λάθος απόφαση", pc(cnt["Λάθος"]), ""), ("Εν μέρει λάθος", pc(cnt["Εν μέρει"]), ""), ("Οριακή", pc(cnt["Οριακή"]), ""),
              ("Συμφωνία με πλειοψηφία", f"{round(100 * ag / len(agree))}%" if agree else "—", "")])
    body = f"""<p class="crumb"><a href="{rel(path, "tilekritiki/")}">Τηλεκριτική</a> / {esc(c["name"])}</p>
<h1>{esc(c["name"])}: τι λέει για τη διαιτησία</h1>
<p class="lead">{esc(c["kind"])}{" · " + esc(c["outlet"]) if c["outlet"] else ""}. Οι τοποθετήσεις {"της" if c.get("fem") else "του"} για τις αμφισβητούμενες φάσεις της Super League, με πηγή για καθεμία.</p>
{k}
<h2>Ποιον δικαιώνει</h2>
<p class="lead">Σε κάθε φάση όπου διαμαρτυρήθηκε μια ομάδα: πόσες φορές {"η" if c.get("fem") else "ο"} {esc(c["name"])} έδωσε δίκιο στην ομάδα και πόσες στον διαιτητή.</p>
{sides_table(c["name"])}
<h2>Φάσεις</h2>
{phase_details(path, list(reversed(mine)))}"""
    page(path, f'{c["name"]}: ανάλυση διαιτησίας Super League · refstats.gr',
         f'Οι αναλύσεις {"της" if c.get("fem") else "του"} {c["name"]} για τις αμφισβητούμενες φάσεις της Super League: πότε συμφώνησε και πότε διαφώνησε με τον διαιτητή.', body, "0.6")
def ann_result(a):
    bm = BYID.get(a["m"]["id"])
    if not bm: return ""
    mine, opp = (bm["gh"], bm["ga"]) if a["team"] == bm["home"] else (bm["ga"], bm["gh"])
    return "Νίκη" if mine > opp else "Ήττα" if mine < opp else "Ισοπαλία"
def ann_item(here, a, show_match=True):
    m = a["m"]; bm = BYID.get(m["id"]); rp = round_path(m)
    title = f'{esc(m["home"])}–{esc(m["away"])}' + (f' {bm["gh"]}–{bm["ga"]}' if bm else "")
    if rp in ROUNDPATHS: title = f'<a href="{rel(here, rp)}">{title}</a>'
    who = " · ".join(x for x in [f'Διαιτητής: {ref_link(here, m["ref"])}' if m.get("ref") else "", f'VAR: {ref_link(here, m["var"])}' if m.get("var") else ""] if x)
    link = f' <a href="{esc(a["link"])}" rel="nofollow noopener" target="_blank">Η ανακοίνωση</a>' if a["link"].startswith("http") else ""
    res = ann_result(a)
    head = f'<b>{team_link(here, a["team"])}</b>' + (f' <span class="res r-{slugify(res)}">{res}</span>' if res else "")
    match = f'<div class="an-m">{title} · {round_label(m)}{" · " + who if who else ""}</div>' if show_match else ""
    return f'<article class="an"><div class="an-h">{head}<time>{fdate(a["date"])}</time></div>{match}<p>{esc(a["text"])}{link}</p></article>'
def ann_block(here, anns, h="h2", title="Επίσημες ανακοινώσεις για τη διαιτησία", show_match=True):
    if not anns: return ""
    return f'<{h}>{title}</{h}><div class="ans">{"".join(ann_item(here, a, show_match) for a in anns)}</div>'
def ann_page():
    path = "tilekritiki/anakoinoseis/"
    cnt = {}
    for a in ANN:
        c = cnt.setdefault(a["team"], {"n": 0, "Ήττα": 0, "Ισοπαλία": 0, "Νίκη": 0}); c["n"] += 1
        if ann_result(a): c[ann_result(a)] += 1
    tr = "".join(f'<tr><td class="l">{team_link(path, t)}</td><td>{c["n"]}</td><td>{c["Ήττα"]}</td><td>{c["Ισοπαλία"]}</td><td>{c["Νίκη"]}</td></tr>'
                 for t, c in sorted(cnt.items(), key=lambda x: (-x[1]["n"], x[0])))
    body = f"""<h1>Τηλεκριτική: ανακοινώσεις ομάδων</h1>
<p class="lead">Οι επίσημες ανακοινώσεις των ομάδων για τη διαιτησία μετά από αγώνες της Super League, με περίληψη και link στο πρωτότυπο.</p>
{tk_tabs(path, path)}
<div class="tablewrap"><table class="t"><tr><th class="l">Ομάδα</th><th>Σύνολο</th><th>Μετά από ήττα</th><th>ισοπαλία</th><th>νίκη</th></tr>{tr}</table></div>
<h2>Όλες οι ανακοινώσεις</h2><div class="ans">{"".join(ann_item(path, a) for a in ANN)}</div>
<p class="note">Οι περιλήψεις είναι δικές μας και αποδίδουν τις θέσεις των ομάδων χωρίς να τις υιοθετούμε.</p>"""
    page(path, "Ανακοινώσεις ομάδων για τη διαιτησία στη Super League · refstats.gr",
         "Όλες οι επίσημες ανακοινώσεις των ομάδων της Super League για τη διαιτησία μετά από αγώνες: ποια ομάδα, για ποιον αγώνα και διαιτητή, με link στο πρωτότυπο.", body, "0.7")
def balance_rows(phases, journalists):
    T = {}
    for p in phases:
        pr = protester(p)
        if not pr: continue
        c, ok, bad = consensus(p, journalists)
        if c not in DECISIVE + ("Ισοψηφία",): continue
        for t in (p["m"]["home"], p["m"]["away"]):
            r = T.setdefault(t, {"n": 0, "plus": 0, "minus": 0})
            r["n"] += 1
            if c in WRONG:
                if t == p["ben"]: r["plus"] += WEIGHT[c]
                elif t == pr: r["minus"] += WEIGHT[c]
    return T
def balance_table(here, phases, journalists):
    T = balance_rows(phases, journalists)
    if not T: return '<div class="empty">Δεν υπάρχουν ακόμα φάσεις με γνώμες.</div>'
    rows = sorted(T.items(), key=lambda x: (-(x[1]["plus"] - x[1]["minus"]), -x[1]["n"], x[0]))
    tr = ""
    for t, r in rows:
        b = r["plus"] - r["minus"]
        k = "pos" if b > 0 else "neg" if b < 0 else "nil"
        tr += (f'<tr><td class="l">{team_link(here, t)}</td><td data-v="{r["n"]}">{r["n"]}</td><td data-v="{r["plus"]}">{nf(r["plus"])}</td>'
               f'<td data-v="{r["minus"]}">{nf(r["minus"])}</td><td data-v="{b}" class="bal {k}"><b>{"+" if b > 0 else "−" if b < 0 else ""}{nf(abs(b))}</b></td></tr>')
    return ('<div class="tablewrap"><table class="t sortable bal-t"><thead><tr><th class="l">Ομάδα</th><th>Φάσεις</th><th><span class="lg">Ευνοήθηκε</span><span class="sm">Υπέρ</span></th><th><span class="lg">Αδικήθηκε</span><span class="sm">Κατά</span></th><th><span class="lg">Ισοζύγιο</span><span class="sm">±</span></th></tr></thead>'
            f'<tbody>{tr}</tbody></table></div>')
def balance_page():
    path = "tilekritiki/isozygio/"
    cur = [p for p in PH if p["m"]["season"] == CUR] or PH
    body = f"""<h1>Τηλεκριτική: ποιος ευνοήθηκε, ποιος αδικήθηκε</h1>
<p class="lead">Πόσες λάθος αποφάσεις ευνόησαν ή αδίκησαν κάθε ομάδα στη σεζόν {esc(CUR)}, σύμφωνα με την πλειοψηφία των σχολιαστών.</p>
{tk_tabs(path, path)}
<h2>Κατά τους τηλεκριτικούς</h2>
{balance_table(path, cur, False)}
<h2>Κατά τους δημοσιογράφους</h2>
{balance_table(path, cur, True)}
<p class="note">Ευνοήθηκε: η ομάδα ωφελήθηκε από απόφαση που η πλειοψηφία έκρινε λάθος. Αδικήθηκε: η ομάδα διαμαρτυρήθηκε και η πλειοψηφία τής έδωσε δίκιο. Φάσεις: όσες αμφισβητούμενες φάσεις της ομάδας έκριναν τουλάχιστον δύο σχολιαστές της κάθε ομάδας, μαζί με τις σωστές αποφάσεις και τις ισοψηφίες, που δεν αλλάζουν το ισοζύγιο. Μια απόφαση «εν μέρει λάθος» (ο διαιτητής έκανε λάθος, αλλά μικρότερο από όσο καταγγέλλει η ομάδα) είναι ουδέτερη και δεν μετράει. Μετράνε μόνο οι αμφισβητούμενες φάσεις που καταγράφουμε, όχι όλες οι αποφάσεις των αγώνων. <a href="{rel(path, "methodologia/")}#tilekritiki">Πώς επιλέγουμε</a></p>"""
    page(path, f"Ισοζύγιο διαιτησίας Super League {CUR}: ποιος ευνοήθηκε κατά τους τηλεκριτικούς · refstats.gr",
         f"Ποιες ομάδες της Super League ευνοήθηκαν ή αδικήθηκαν από λάθος αποφάσεις διαιτητών στη σεζόν {CUR}, κατά την πλειοψηφία των τηλεκριτικών και των δημοσιογράφων.", body, "0.8")
def tk_tabs(here, cur):
    t = [("tilekritiki/", "Φάσεις")] + ([("tilekritiki/isozygio/", "Ισοζύγιο")] if PH else []) + [("tilekritiki/sxoliastes/", "Σχολιαστές")] + ([("tilekritiki/anakoinoseis/", "Ανακοινώσεις")] if ANN else [])
    return '<nav class="subtabs">' + "".join(f'<a href="{rel(here, p)}"{" aria-current=\"page\"" if p == cur else ""}>{l}</a>' for p, l in t) + '</nav>'
def critic_stats(c):
    mine = [p for p in PH if c["name"] in p["ops"]]
    n = len(mine)
    ref = sum(1 for p in mine if p["ops"][c["name"]]["v"] == "Σωστή")
    agree = [p for p in mine if consensus(p)[0] in DECISIVE and p["ops"][c["name"]]["v"] in DECISIVE]
    ag = sum(1 for p in agree if p["ops"][c["name"]]["v"] == consensus(p)[0])
    return n, (f"{round(100 * ref / n)}%" if n else "—"), (f"{round(100 * ag / len(agree))}%" if agree else "—")
def tilekritiki_index():
    path = "tilekritiki/"
    cur = [p for p in PH if p["m"]["season"] == CUR] or PH
    wrong = sum(1 for p in cur if consensus(p)[0] in WRONG)
    groups = {}
    for p in cur:
        groups.setdefault((PHASE_ORDER.get(p["m"]["phase"], 9), p["m"]["round"], p["m"]["phase"]), []).append(p)
    secs = ""
    for i, (k, v) in enumerate(sorted(groups.items(), reverse=True)):
        lab = round_label(v[0]["m"]).capitalize()
        if i == 0:
            secs += f'<h2>{lab}</h2>{phase_cards(path, v, howto=False)}'
            if len(groups) > 1: secs += '<h2 style="margin-top:30px">Προηγούμενες αγωνιστικές</h2>'
            continue
        nm = len({p["m"]["id"] for p in v}); w = sum(1 for p in v if consensus(p)[0] in WRONG)
        hot = sorted({f'{p["m"]["home"]}–{p["m"]["away"]}' for p in v if is_hot(p["m"]["id"])})
        hs = f' · <span class="hot">HOT</span> {esc(", ".join(hot))}' if hot else ""
        secs += (f'<details class="rd"><summary><b>{lab}</b><span>{len(v)} φάσ{"η" if len(v) == 1 else "εις"} σε {nm} αγών{"α" if nm == 1 else "ες"} · '
                 f'{w} λάθος{hs}</span></summary>{phase_cards(path, v, howto=False, head="h3")}</details>')
    body = f"""<h1>Τηλεκριτική</h1>
<p class="lead">Τι είπαν οι τηλεκριτικοί για τις αμφισβητούμενες φάσεις: {len(cur)} φάσ{"η" if len(cur) == 1 else "εις"}, {wrong} λάθος απόφασ{"η" if wrong == 1 else "εις"} κατά την πλειοψηφία τους.</p>
{tk_tabs(path, path)}
<p class="scope">Καταγράφουμε μόνο φάσεις που αμφισβητήθηκαν πραγματικά. Οι ξεκάθαρες αποφάσεις δεν μπαίνουν, ακόμα κι αν τις σχολίασαν οι τηλεκριτικοί. <a href="{rel(path, "methodologia/")}#tilekritiki">Πώς επιλέγουμε</a></p>
{HOWTO}
{secs}"""
    page(path, f"Τηλεκριτική Super League {CUR}: Βαρούχας, Κουτσιαύτης και άλλοι για τις φάσεις · refstats.gr",
         f"Οι αμφισβητούμενες φάσεις κάθε αγωνιστικής της Super League και τι είπαν οι τηλεκριτικοί διαιτησίας: σωστή ή λάθος απόφαση και γιατί.", body, "0.8")
    path = "tilekritiki/sxoliastes/"
    def rows(kind):
        tr = ""
        for c in [c for c in CRITICS if (c["kind"] != "Δημοσιογράφος") == (kind == "t")]:
            n, ref, ag = critic_stats(c)
            tr += f'<tr><td class="l"><a href="{rel(path, "tilekritiki/" + c["slug"] + "/")}">{esc(c["name"])}</a><span class="sub">{esc(c["outlet"])}</span></td><td>{n}</td><td>{ref}</td><td>{ag}</td></tr>'
        return tr
    hdr = '<tr><th class="l">{}</th><th>Φάσεις</th><th>Με τον διαιτητή</th><th>Με την πλειοψηφία</th></tr>'
    t, j = rows("t"), rows("j")
    tables = (f'<div class="tablewrap"><table class="t crit">{hdr.format("Τηλεκριτικοί")}{t}</table></div>' if t else "") + \
             (f'<div class="tablewrap"><table class="t crit j">{hdr.format("Δημοσιογράφοι")}{j}</table></div>' if j else "")
    body = f"""<h1>Τηλεκριτική: οι σχολιαστές</h1>
<p class="lead">Πόσο συχνά κάθε σχολιαστής δίνει δίκιο στον διαιτητή και πόσο συμφωνεί με την πλειοψηφία των τηλεκριτικών.</p>
{tk_tabs(path, path)}
{tables}
<p class="note">«Με τον διαιτητή»: ποσοστό φάσεων που έκρινε την απόφαση σωστή. «Με την πλειοψηφία»: πόσο συχνά η κρίση του (σωστή/λάθος) συμπίπτει με την πλειοψηφία των τηλεκριτικών.</p>
{sides_map(path)}"""
    page(path, "Τηλεκριτικοί διαιτησίας Super League: ποιος συμφωνεί με ποιον · refstats.gr",
         "Οι τηλεκριτικοί και οι δημοσιογράφοι που σχολιάζουν τη διαιτησία της Super League: πόσο συχνά δικαιώνουν τον διαιτητή και πώς κρίνουν τις φάσεις κάθε ομάδας.", body, "0.7")

def static_pages():
    page("methodologia/", "Μεθοδολογία · refstats.gr", "Πώς καταγράφει το refstats.gr τα στατιστικά διαιτησίας: τι μετράει ως πέναλτι, φάση VAR και ισοζύγιο διαιτησίας.", f"""<div class="prose">
<h1>Πώς μετράμε</h1>
<p>Καταγράφουμε αποφάσεις, όχι κρίσεις. Δεν λέμε αν ένα πέναλτι ήταν σωστό. Μετράμε ότι δόθηκε.</p>
<h2>Ισοζύγιο διαιτησίας</h2>
<p><code>(πέναλτι υπέρ + VAR υπέρ + κόκκινες υπέρ) − (πέναλτι κατά + VAR κατά + κόκκινες κατά)</code></p>
<p>Κόκκινες υπέρ είναι οι αποβολές παικτών του αντιπάλου και κόκκινες κατά οι αποβολές παικτών της ομάδας.</p>
<p>Ένα πέναλτι που δόθηκε μετά από VAR μετράει και στα πέναλτι και στις φάσεις VAR.</p>
<h2>Φάσεις VAR</h2>
<p>Μετράει μόνο η επέμβαση που άλλαξε την απόφαση του διαιτητή: πέναλτι που δόθηκε ή ακυρώθηκε, κόκκινη που δόθηκε ή ακυρώθηκε, γκολ που ακυρώθηκε ή κατοχυρώθηκε. Ένας έλεγχος που επιβεβαίωσε την απόφαση του γηπέδου δεν μετράει. Κάθε επέμβαση χρεώνεται υπέρ της ομάδας που ωφελήθηκε.</p>
<h2>Κάρτες και γκολ</h2>
<ul><li>Κόκκινες: απευθείας κόκκινες και αποβολές με δεύτερη κίτρινη. Η δεύτερη κίτρινη δεν μετράει στις κίτρινες.</li>
<li>Κάρτες σε προπονητές και πάγκο δεν μετράνε.</li>
<li>Ακυρωθέντα γκολ: γκολ της ομάδας που δεν μέτρησαν, είτε από τον διαιτητή ή τον βοηθό είτε μετά από VAR.</li></ul>
<h2>Τι δεν δείχνουν τα νούμερα</h2>
<p>Ένα θετικό ισοζύγιο δεν σημαίνει εύνοια. Μια ομάδα που επιτίθεται περισσότερο κερδίζει περισσότερα πέναλτι. Γι' αυτό στις σελίδες ομάδων και διαιτητών συγκρίνουμε κάθε ομάδα με τον δικό της μέσο όρο. Συνδυασμοί διαιτητή και ομάδας με λιγότερους από 5 αγώνες σημειώνονται ως μικρό δείγμα.</p>
<h2 id="tilekritiki">Τηλεκριτική</h2>
<h3>Ανακοινώσεις ομάδων</h3>
<p>Καταγράφουμε τις επίσημες ανακοινώσεις των ομάδων για τη διαιτησία που βγαίνουν μετά από αγώνα. Μετράνε μόνο οι ανακοινώσεις της ΠΑΕ που αγωνίζεται στη Super League, από το επίσημο site ή τα επίσημα social της· ανακοινώσεις ερασιτεχνικών τμημάτων, σωματείων ή συνδέσμων φιλάθλων δεν μπαίνουν, εκτός αν τις υιοθετήσει η ΠΑΕ. Δεν καταγράφουμε επίσης non-papers, «διαρροές» ή πληροφορίες από «κύκλους» της ομάδας, ούτε δηλώσεις και αναρτήσεις προέδρων, παραγόντων, προπονητών ή παικτών. Η περίληψη είναι δική μας και αποδίδει τις θέσεις της ομάδας χωρίς να τις υιοθετούμε· το πλήρες κείμενο βρίσκεται στο link της πηγής.</p>
<h3>Ποιες φάσεις μπαίνουν</h3>
<p>Δεν καταγράφουμε κάθε φάση που σχολίασαν οι τηλεκριτικοί, μόνο όσες αμφισβητήθηκαν πραγματικά. Μια φάση μπαίνει όταν ισχύει τουλάχιστον ένα από τα παρακάτω:</p>
<ul><li>τουλάχιστον ένας τηλεκριτικός έκρινε την απόφαση λάθος ή οριακή·</li>
<li>η απόφαση έκρινε ή επηρέασε σημαντικά το αποτέλεσμα και συζητήθηκε ευρέως·</li>
<li>μια ομάδα διαμαρτυρήθηκε επίσημα για αυτήν.</li></ul>
<p>Ξεκάθαρες αποφάσεις δεν μπαίνουν, ακόμα κι αν σχολιάστηκαν: ένα πέναλτι που ζητήθηκε ενώ η μπάλα βρήκε στο στήθος, ένα πέναλτι που δόθηκε για καθαρή ανατροπή, ένα γκολ που ακυρώθηκε από το VAR για εμφανές οφσάιντ. Γι' αυτό τα ποσοστά «Με τον διαιτητή» αφορούν μόνο δύσκολες φάσεις και δεν δείχνουν πόσο καλά σφύριξε συνολικά ένας διαιτητής.</p>
<p>Για τις αμφισβητούμενες φάσεις κάθε αγωνιστικής καταγράφουμε τι είπαν δημόσια οι τηλεκριτικοί διαιτησίας και δημοσιογράφοι που σχολιάζουν τη διαιτησία. Κάθε τοποθέτηση έχει πηγή και αποδίδεται με δικά μας λόγια σε μία πρόταση. «Σωστή» σημαίνει ότι ο σχολιαστής συμφώνησε με την τελική απόφαση, «Λάθος» ότι διαφώνησε, «Εν μέρει» ότι ο διαιτητής έκανε λάθος αλλά μικρότερο από όσο καταγγέλλει η ομάδα (π.χ. η ομάδα ζητούσε κόκκινη, έπρεπε φάουλ και κίτρινη, δεν δόθηκε τίποτα) και «Οριακή» ότι τη θεώρησε αμφίβολη ή δεν πήρε ξεκάθαρη θέση. Η κρίση «εν μέρει» είναι ουδέτερη: δεν δικαιώνει την ομάδα που διαμαρτυρήθηκε, ούτε σημαίνει ότι ευνοήθηκε ο αντίπαλος. Αν πλειοψηφεί, η φάση χαρακτηρίζεται «εν μέρει λάθος» και δεν μετράει στα ισοζύγια ούτε στα λάθη των διαιτητών. Συμπέρασμα βγάζουμε μόνο όταν έχουν τοποθετηθεί τουλάχιστον δύο τηλεκριτικοί (ή δύο δημοσιογράφοι, για τον πίνακα των δημοσιογράφων)· μια φάση με μία μόνο γνώμη εμφανίζεται, αλλά δεν μετράει στα ισοζύγια.</p>
<p>Το συμπέρασμα κάθε φάσης είναι η απλή πλειοψηφία μόνο των τηλεκριτικών· οι δημοσιογράφοι εμφανίζονται χωριστά και δεν μετρούν σε αυτό. Αν ένας σχολιαστής θεωρεί ότι η θέση του αποδόθηκε λάθος, μπορεί να μας γράψει στο {mail_link()} και τη διορθώνουμε.</p>
<p>Ομάδα που διαμαρτυρήθηκε είναι η αντίπαλη αυτής που ωφελήθηκε από την απόφαση. Όταν ένας σχολιαστής κρίνει την απόφαση σωστή, πηγαίνει με τον διαιτητή· όταν την κρίνει λάθος, δίνει δίκιο στην ομάδα που διαμαρτυρήθηκε.</p>
<p>Στο «Ποιον δικαιώνει» μετράμε, για κάθε σχολιαστή και κάθε ομάδα, τις φάσεις όπου διαμαρτυρήθηκε η ομάδα: πόσες φορές ο σχολιαστής τής έδωσε δίκιο και πόσες έδωσε δίκιο στον διαιτητή. Οι οριακές τοποθετήσεις δεν μετρούν. Τα νούμερα περιγράφουν τοποθετήσεις, δεν χαρακτηρίζουν πρόσωπα.</p>
<h2>Πηγές</h2>
<p>Ορισμοί της ΚΕΔ, επίσημα φύλλα αγώνα και βίντεο των φάσεων. Κάθε αγώνας και κάθε φάση VAR στη βάση έχει πηγή. Αν βρεις λάθος, στείλε μας την πηγή και θα το διορθώσουμε.</p>
</div>""", "0.4")
    if GA4:
        priv = """<p>Το refstats.gr δεν ζητά προσωπικά στοιχεία και δεν εμφανίζει διαφημίσεις.</p>
<h2>Μέτρηση επισκεψιμότητας</h2>
<p>Χρησιμοποιούμε το Google Analytics 4 για να μετράμε πόσοι επισκέπτονται τις σελίδες και από πού έρχονται. Το Google Analytics φορτώνεται και αποθηκεύει cookies <b>μόνο αν πατήσεις «Αποδοχή»</b> στο σχετικό μήνυμα. Αν πατήσεις «Απόρριψη», δεν φορτώνεται καθόλου. Μπορείς να αλλάξεις την επιλογή σου οποτεδήποτε από τον σύνδεσμο «Ρυθμίσεις cookies» στο κάτω μέρος κάθε σελίδας.</p>
<p>Τα δεδομένα επεξεργάζεται η Google σύμφωνα με τους <a href="https://policies.google.com/privacy" rel="noopener" target="_blank">όρους απορρήτου της</a>. Η επιλογή σου αποθηκεύεται μόνο στον browser σου.</p>"""
    else:
        priv = "<p>Το refstats.gr δεν χρησιμοποιεί cookies, δεν ζητά προσωπικά στοιχεία και δεν εμφανίζει διαφημίσεις.</p>"
    page("aporrito/", "Πολιτική απορρήτου · refstats.gr", "Πολιτική απορρήτου του refstats.gr.", f"""<div class="prose">
<h1>Πολιτική απορρήτου</h1>
{priv}
<h2>Γραμματοσειρές και φιλοξενία</h2>
<p>Η σελίδα φορτώνει γραμματοσειρές από τις Google Fonts, οπότε η Google λαμβάνει τη διεύθυνση IP του επισκέπτη κατά τη φόρτωσή τους. Η φιλοξενία γίνεται στο GitHub Pages, που κρατά τεχνικά αρχεία καταγραφής για λόγους ασφαλείας.</p>
<p>Για οποιοδήποτε θέμα σχετικά με τα δεδομένα ή το απόρρητο, γράψε μας στο {mail_link()}.</p>
</div>""", "0.1")

# ---------------------------------------------------------------- build
if os.path.isdir(OUT):
    shutil.rmtree(OUT)
os.makedirs(OUT)
shutil.copytree(os.path.join(ROOT, "assets"), os.path.join(OUT, "assets"))
ROUNDPATHS = {round_path(m) for m in MATCHES}
MATCHPATHS.update(match_path(m) for m in MATCHES)
home_page(CUR, "")
for s in SEASONS[1:]:
    home_page(s, f"sezon/{s}/")
for t in sorted({t for m in MATCHES for t in (m["home"], m["away"])}):
    team_page(t)
for s_ in SEASONS: refs_index(s_)
for p in sorted({p for m in MATCHES for p in (m["ref"], m["var"]) if p}):
    ref_page(p)
for s in SEASONS:
    for first in rounds_of(season_ms(s)):
        round_page(s, first)
rounds_index()
orismoi_page()
for m in MATCHES:
    match_page(m)
if TK:
    tilekritiki_index()
if PH:
    balance_page()
if ANN:
    ann_page()
if PH:
    for c in CRITICS:
        critic_page(c)
static_pages()
# 404, robots, sitemap, CNAME
page("404/", "Η σελίδα δεν βρέθηκε · refstats.gr", "", f'<h1>Η σελίδα δεν βρέθηκε</h1><p class="lead"><a href="/">Επιστροφή στην αρχική</a></p>', canonical="")
shutil.move(os.path.join(OUT, "404", "index.html"), os.path.join(OUT, "404.html")); os.rmdir(os.path.join(OUT, "404"))
open(os.path.join(OUT, "robots.txt"), "w").write(f"User-agent: *\nAllow: /\nSitemap: {SITE}/sitemap.xml\n")
today = DATA_TIME.strftime("%Y-%m-%d")
open(os.path.join(OUT, "data-stamp.json"), "w", encoding="utf-8").write(json.dumps({"hash": DATA_HASH, "updated": DATA_TIME.isoformat()}))
open(os.path.join(OUT, "sitemap.xml"), "w", encoding="utf-8").write(
    '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
    + "".join(f"<url><loc>{esc(SITE + '/' + p)}</loc><lastmod>{today}</lastmod><priority>{pr}</priority></url>\n" for p, pr in PAGES)
    + "</urlset>\n")
if CFG.get("custom_domain"):
    open(os.path.join(OUT, "CNAME"), "w").write(CFG["custom_domain"] + "\n")
open(os.path.join(OUT, ".nojekyll"), "w").write("")
for w in WARN: print("ΠΡΟΣΟΧΗ: " + w)
for s_, (d, n) in sorted(PROGRESS.items()): print(f"ΚΡΥΦΗ ΣΕΖΟΝ {s_}: {d} από {n} αγώνες συμπληρωμένοι ({round(100 * d / n) if n else 0}%) — δεν εμφανίζεται στο site")
print(f"OK: {len(MATCHES)} αγώνες, {sum(len(m['var_items']) for m in MATCHES)} φάσεις VAR, {len(PH)} αμφισβητούμενες φάσεις, {len(PAGES)} σελίδες -> {OUT}")
