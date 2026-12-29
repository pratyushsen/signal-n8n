"""Three steps. Facts stay separate from the seller's hypotheses."""

from datetime import date, datetime, timezone
import json, re, uuid
import research as R

RULES = json.loads((R.ROOT / "fit.json").read_text())
MIN = 0.7


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def target(g):
    def fmt(v):
        unit = g["unit"]
        n = f"{v:,}" if isinstance(v, (int, float)) else str(v)
        if unit.startswith("₹"):
            return "₹" + n + " crore"
        if unit.startswith("USD"):
            return "$" + n + " " + unit[4:]
        return n + ("" if unit == "%" else " ") + unit

    if g["target"] == 0:
        return g["unit"]
    value = fmt(g["target"])
    if g["qualifier"] not in ("stated", "chart target"):
        value = g["qualifier"] + " " + value
    return (
        "from " + fmt(g["baseline"]) + " to " if g["baseline"] is not None else ""
    ) + value


def rank(g, items, role):
    rule = next((r for r in RULES if re.search(r["match"], g["metric"], re.I)), None)
    signal = next(
        (
            s
            for s in items
            if rule
            and s["topic"] == rule["topic"]
            and 0 <= ((date(2026,12,28) if g["status"]=="demo_summary" else date.today()) - date.fromisoformat(s["date"])).days <= 365
        ),
        None,
    )
    official = "Directory" not in g["report_basis"]
    q = 1 if official and signal else 0.85 if official else 0.6
    fit = rule["strength"] if rule else 0
    if (
        "revenue officer" in role.lower()
        and rule
        and rule["topic"] not in ("retail", "distribution")
    ):
        fit = 0
    if "operating officer" in role.lower() and rule and rule["topic"] == "trading":
        fit = 0
    if (
        "procurement" in role.lower()
        and rule
        and rule["topic"] not in ("retail", "procurement")
    ):
        fit = 0
    score = round(0.4 * q + 0.6 * fit, 3)
    reason = "No supported seller use case"
    if rule:
        reason = (
            "Weak link to the buyer or product"
            if fit < 0.65
            else "Filing recency needs review"
            if q < 0.7
            else "Eligible"
        )
    due = g["horizon"] or ""
    if re.fullmatch(r"20\d\d", due) and int(due) < date.today().year:
        reason = "Target date passed"
    if score < MIN and reason == "Eligible":
        reason = "Below threshold"
    return dict(
        goal=g,
        display=target(g),
        rule=rule,
        signal=signal,
        quality=q,
        fit=fit,
        score=score,
        reason=reason,
    )


def draft(p, item, mode="Standard"):
    g = item["goal"]
    brand = p["company"]
    first = p["prospect_name"].split()[0]
    rule = item["rule"]
    value = item["display"]
    metric = g["metric"].replace("NFR", "non-fuel retail")
    if rule["topic"] == "retail" and "revenues" in metric:
        goal = (
            f"{brand}’s report sets a goal of growing non-fuel retail revenue {value}."
        )
    elif rule["topic"] == "trading" and "trading portfolio" in metric:
        goal = (
            f"I read that {brand} is aiming for {value} in trading portfolio revenue."
        )
    elif rule["topic"] == "distribution" and "SERVO" in metric:
        goal = f"I saw {brand}’s ambition to expand the SERVO network to {value}."
    else:
        goal = f"I noticed this target in {brand}’s annual report: {metric} ({value})."
    event = item["signal"]
    hook = event["fact"] + "." if event else goal
    if event:
        hook = "I saw that " + hook
    offer = rule["offer"]
    topic = rule["use"]
    q = rule["question"]
    team = "finance"
    if "operating" in p["designation"].lower():
        team = "operations"
    elif "revenue" in p["designation"].lower():
        team = "revenue"
    elif "procurement" in p["designation"].lower():
        team = "procurement"
    owner_question = f"Does your {team} team own {topic}, or does that sit with another group?"
    entries = [
        ("Event" if event else "Observation", topic.capitalize(), [hook, q, offer]),
        (
            "Goal",
            f"{brand} · {topic}",
            [goal, offer, "Would a short example of " + topic + " be useful?"],
        ),
        ("Role", "A question about " + topic, [owner_question, goal, offer]),
    ]
    result = []
    for angle, subject, parts in entries:
        if mode == "Shorter":
            parts = [s for s in parts if s != offer]
        if mode == "Softer CTA":
            parts = [
                (
                    "Would it be useful if I sent a one-page example of " + topic + "?"
                    if s.endswith("?")
                    else s
                )
                for s in parts
            ]
        if mode == "Question first":
            parts.sort(key=lambda s: not s.endswith("?"))
            if angle == "Role":
                parts = [owner_question, offer, goal]
        body = "Hi " + first + ",\n\n" + "\n\n".join(parts) + "\n\nBest,\n[Your name]"
        result.append(dict(angle=angle, subject=subject, body=body))
    return result


def research(data, emit):
    p = {
        k: " ".join(str(data.get(k, "")).split())[:110]
        for k in ("company", "prospect_name", "company_domain", "designation")
    }
    run = dict(
        id=uuid.uuid4().hex,
        created=now(),
        prospect=p,
        log=[],
        status="Researching",
        versions=[],
        ranked=[],
        news=[],
    )

    def log(stage, text):
        entry = dict(stage=stage, text=text, time=now())
        run["log"].append(entry)
        emit(entry)

    def hold(reason):
        run.update(status="Hold", reason=reason)
        log("Hold", reason)
        return run

    log("Research", "Checking company, domain and buyer role")
    problem = R.validate(p)
    if problem:
        return hold(problem)
    refresh = data.get("refresh") is True
    try:
        report = R.get_report(
            p, refresh, lambda msg: log("Research", msg.split(" · /")[0])
        )
        run["report"] = {
            k: report[k]
            for k in ("url", "year", "basis", "checked", "company", "sha256")
        }
        proof = R.role_proof(p, report)
        if not proof:
            return hold(
                "No name and role match in the filing. Check the executive’s current employer and title."
            )
        run["proof"] = proof
        log(
            "Research",
            "Role matched in filing. Current employment still needs human confirmation.",
        )
        items = R.context(p, refresh, lambda msg: log("Research", msg))
        if data.get("news"):
            log("Research", "Checking recent public headlines for additional leads")
            try:
                run["news"] = R.headlines(p["company"])
            except Exception:
                log("Research", "News feed unavailable. Using filing evidence only.")
        run['goals']=report['goals']
        run['signals']=items
        run['status']='Matched'
        return run
    except Exception as err:
        return hold('Research incomplete. '+str(err)[:240])


def qualify(run,emit):
    if run['status']!='Matched': raise ValueError('Missing role proof')
    goals=run.pop('goals')
    signals=run.pop('signals')
    run['ranked']=sorted((rank(g,signals,run['prospect']['designation']) for g in goals),key=lambda r:-r['score'])
    selected=next((i for i in run['ranked'] if i['reason']=='Eligible'),None)
    if selected:
        run.update(status='Qualified',selected=selected['goal']['goal_id'])
        text=selected['rule']['use'].capitalize()+' ranked highest across '+str(len(goals))+' targets.'
    else:
        text='No target passed both evidence and seller fit. Do not infer buying intent.'
        run.update(status='Hold',reason=text)
    entry=dict(stage='Qualify',text=text,time=now())
    run['log'].append(entry)
    emit(entry)
    return run


def compose(run,emit):
    if run['status']!='Qualified': raise ValueError('No eligible goal')
    entry=dict(stage='Draft',text='Generating three drafts and checking numbers, length and CTA',time=now())
    emit(entry)
    run['log'].append(entry)
    revise(run,run['selected'],'Standard','Initial drafts')
    run['log'].append(dict(stage='Review',text='Human confirmation required. No email sent.',time=now()))
    return run


def revise(run, gid, mode, comment):
    item = next(
        (
            i
            for i in run["ranked"]
            if i["goal"]["goal_id"] == gid and i["reason"] == "Eligible"
        ),
        None,
    )
    if not item:
        raise ValueError("Choose a qualified goal.")
    if mode not in ["Standard", "Shorter", "Softer CTA", "Question first"]:
        raise ValueError("Choose a revision action.")
    drafts = draft(run["prospect"], item, mode)
    source = (
        item["goal"]["evidence"]
        + " "
        + (item["signal"] or {}).get("fact", "")
        + " "
        + run["prospect"]["company"]
    )
    for d in drafts:
        if len(d["body"].split()) > 120 or d["body"].count("?") != 1:
            raise ValueError("Length or CTA check failed.")
        if set(re.findall(r"\d+(?:\.\d+)?", d["body"].replace(",", ""))) - set(
            re.findall(r"\d+(?:\.\d+)?", source.replace(",", ""))
        ):
            raise ValueError("A number in the draft does not appear in evidence.")
    run["versions"].append(
        dict(goal=gid, mode=mode, comment=comment, at=now(), drafts=drafts)
    )
    run["status"] = "Review"


def review(run, data):
    if run["status"] != "Review":
        raise ValueError("This run is closed.")
    if data.get("version") != len(run["versions"]):
        raise ValueError("Version changed. Reopen this run.")
    action = data["action"]
    comment = data.get("comment", "")[:600]
    if action == "Revise":
        revise(run, data["goal"], data["mode"], comment)
    elif action == "Reject":
        run.update(status="Rejected", decision=dict(comment=comment, at=now()))
    elif action == "Approve":
        if data.get("confirmed") is not True:
            raise ValueError("Confirm the recipient, facts and final edits.")
        subject = data["subject"].strip()
        body = data["body"].strip()
        if not subject or not body or len(body.split()) > 120:
            raise ValueError("Enter a subject and 1–120 words.")
        original = run["versions"][-1]["drafts"][int(data["index"])]
        run.update(
            status="Approved",
            decision=dict(
                comment=comment,
                at=now(),
                subject=subject,
                body=body,
                angle=original["angle"],
                human_edited=(
                    body != original["body"] or subject != original["subject"]
                ),
            ),
        )
    else:
        raise ValueError("Unknown action.")
    run["log"].append(dict(stage="Review", time=now(), text=action + " · " + comment))
    return run
