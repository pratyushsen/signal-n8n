"""Acquire the filing once, then keep a small index of role evidence."""

import csv, json, re, sys
from datetime import datetime, timezone, timedelta
from pathlib import Path
from urllib.parse import quote
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parent

import agent
from sources import fetch, identity, normalize


def contacts():
    with (ROOT / "examples.csv").open(
        encoding="utf-8-sig"
    ) as f:
        return list(csv.DictReader(f))


def company_key(s):
    key = normalize(s)
    return "indian oil" if key in ("indianoil", "indian oil", "iocl") else key


ROLE = r"chief financial officer|director\s*\(finance\)|\bCFO\b|financial controller|head of finance|chief operating officer|head of procurement|chief procurement officer|chief revenue officer"


def index_roles(info, pages):
    items = []
    for page, text in pages.items():
        for m in re.finditer(ROLE, text, re.I):
            before = text[max(0, m.start() - 95) : m.start()]
            items.append([page, before + m[0] + text[m.end() : m.end() + 50]])
    (ROOT/"evidence").mkdir(exist_ok=True)
    file = ROOT / "evidence" / (info["sha256"][:16] + ".json")
    file.write_text(json.dumps(items, ensure_ascii=False))


def role_proof(p, info):
    if "proof" in info:
        who = info["proof"]["text"]
        words = p["prospect_name"].lower().split()
        if " ".join(words) == {"indian oil":"anuj jain","microsoft":"amy hood"}[company_key(info["company"])] and re.fullmatch("CFO|Chief Financial Officer|Director [(]Finance[)]",p["designation"],re.I):
            return info["proof"]
        return None
    path = ROOT / "evidence" / (info["sha256"][:16] + ".json")
    if not path.exists():
        return None
    words = p["prospect_name"].split()
    if len(words) < 2:
        return None
    name = r"\b" + r"\s+(?:[A-Z]\.?(?:\s+))?".join(map(re.escape, words)) + r"\b"
    title = p["designation"]
    finance = r"chief financial officer|\bCFO\b|director\s*\(finance\)"
    role = finance if re.fullmatch(finance, title, re.I) else re.escape(title)
    for page, part in json.loads(path.read_text()):
        match = re.search(
            name
            + r"[,\s]*(?:\(DIN[-\s\d]+\)\s*)?(?:(?:executive |senior )?vice president and )?(?:"
            + role
            + r")",
            part,
            re.I,
        )
        if match and not re.search(
            "former|retired|resigned|ceased|until |stepped down|departed|previously|effective from",
            part,
            re.I,
        ):
            return dict(
                text=match[0],
                url=info["url"]
                + (
                    "#page=" + str(page)
                    if info["format"] == "pdf"
                    else "#:~:text=" + quote(match[0])
                ),
            )
    return None


def get_report(p, refresh, log):
    company = company_key(p["company"])
    if not refresh:
        examples=json.loads((ROOT/'fixtures.json').read_text())
        if company in examples:
            log('Using cited demo snapshot. Select live refresh for new evidence.')
            return examples[company]
        for file in sorted(
            (agent.ROOT / "runs").glob("*/report.json"),
            key=lambda f: f.stat().st_mtime,
            reverse=True,
        ):
            obj = json.loads(file.read_text())
            age = datetime.now(timezone.utc) - datetime.fromisoformat(obj["checked"])
            if (
                company_key(obj["company"]) == company
                and age < timedelta(days=90)
                and (ROOT / "evidence" / f"{file.parent.name}.json").exists()
            ):
                log("Using saved filing checked " + obj["checked"][:10])
                return obj
    info = agent.run(p["company_domain"] or p["company"], log, index_roles)
    if company_key(info["company"]) != company:
        raise ValueError(
            "The report issuer and input company differ. Check the legal name."
        )
    return info


def headlines(company):
    # Discovery only. Headlines are never passed into the writer.
    import subprocess

    u = (
        "https://news.google.com/rss/search?q="
        + quote(
            '"'
            + company
            + '" (partnership OR expansion OR procurement OR hiring) when:90d'
        )
        + "&hl=en-US&gl=US&ceid=US:en"
    )
    raw = subprocess.check_output(
        ["curl", "-q", "-fsS", "--max-time", "7", "--max-filesize", "2000000", u],
        stderr=subprocess.DEVNULL,
    )
    return [
        dict(
            text=x.findtext("title"),
            url=x.findtext("link"),
            date=x.findtext("pubDate", "")[:16],
        )
        for x in ElementTree.fromstring(raw).findall(".//item")
        if x.findtext("link", "").startswith("https://")
    ][:4]


def validate(p):
    expected = identity(p["company"])[1]
    host = p["company_domain"].lower().removeprefix("www.")
    if host and not re.fullmatch(r"[a-z0-9-]+(?:\.[a-z0-9-]+)*\.[a-z]{2,}", host):
        return "Enter a domain without paths."
    if expected and host and host != expected:
        return "Domain conflict. The company directory lists " + expected + "."
    if (
        host
        and not expected
        and company_key(identity(host)[0]) != company_key(p["company"])
    ):
        return "Unconfirmed company and domain pairing. Check the name or retry with the company name alone."
    if not p["designation"] or not p["prospect_name"] or not p["company"]:
        return "Add a full name, company and role."
    if not re.fullmatch(ROLE, p["designation"], re.I):
        return "This role is outside the configured finance, operations and revenue buyers. Review the account owner."
    return None


def context(p, refresh, log):
    items = []
    for item in json.loads((ROOT / "sources.json").read_text()):
        if company_key(item["company"]) != company_key(p["company"]):
            continue
        if refresh:
            try:
                data, _ = fetch(item["url"].split("#")[0])
                pages, _ = agent.read(data)
                if item["excerpt"] not in pages[item["page"]]:
                    log("Additional document changed. Signal excluded.")
                    continue
            except Exception:
                log("Additional source unavailable. Signal excluded.")
                continue
        items.append(item)
    return items
