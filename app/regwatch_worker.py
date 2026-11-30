
"""ARA V0.5: Federal Register FinCEN discovery worker.

Scheduled publication discovery only.
Does not determine regulatory applicability or compliance.
"""
import json
import os
from datetime import datetime, timedelta, timezone

import requests
from sqlalchemy import create_engine, text

API = "https://www.federalregister.gov/api/v1/documents.json"
SOURCE = "federal_register_fincen"


def poll():
    engine = create_engine(
        os.environ["DATABASE_URL"],
        pool_pre_ping=True,
    )

    since = (
        datetime.now(timezone.utc) - timedelta(days=365)
    ).date().isoformat()

    params = {
        "conditions[publication_date][gte]": since,
        "conditions[agencies][]":
            "financial-crimes-enforcement-network",
        "per_page": 100,
        "order": "newest",
        "fields[]": [
            "document_number",
            "title",
            "html_url",
            "publication_date",
            "type",
        ],
    }

    run_id = None
    inserted = 0
    status = "error"
    error = None

    try:
        with engine.begin() as conn:
            run_id = conn.execute(
                text("""
                    INSERT INTO public.regulatory_poll_runs
                        (source, status)
                    VALUES (:source, 'running')
                    RETURNING id
                """),
                {"source": SOURCE},
            ).scalar_one()

        for page in range(1, 6):
            response = requests.get(
                API,
                params={**params, "page": page},
                timeout=25,
            )
            response.raise_for_status()
            payload = response.json()

            if not isinstance(payload, dict):
                raise RuntimeError(
                    "Federal Register response is not an object"
                )

            if (
                payload.get("count") == 0
                and "results" not in payload
            ):
                records = []
            else:
                records = payload.get("results")
                if not isinstance(records, list):
                    raise RuntimeError(
                        "Unexpected Federal Register response: "
                        f"{str(payload)[:700]}"
                    )

            with engine.begin() as conn:
                for doc in records:
                    required = (
                        "document_number",
                        "title",
                        "html_url",
                    )
                    if (
                        not isinstance(doc, dict)
                        or not all(
                            doc.get(k) for k in required
                        )
                    ):
                        raise ValueError(
                            "Publication missing required fields: "
                            f"{str(doc)[:300]}"
                        )

                    result = conn.execute(
                        text("""
                            INSERT INTO public.regulatory_events
                                (
                                    source,
                                    source_id,
                                    title,
                                    url,
                                    publication_date,
                                    document_type,
                                    raw_metadata
                                )
                            VALUES
                                (
                                    :source,
                                    :source_id,
                                    :title,
                                    :url,
                                    :publication_date,
                                    :document_type,
                                    CAST(:raw_metadata AS jsonb)
                                )
                            ON CONFLICT (source, source_id)
                            DO NOTHING
                            RETURNING id
                        """),
                        {
                            "source": SOURCE,
                            "source_id":
                                doc["document_number"],
                            "title": doc["title"],
                            "url": doc["html_url"],
                            "publication_date":
                                doc.get("publication_date"),
                            "document_type":
                                doc.get("type"),
                            "raw_metadata":
                                json.dumps(doc),
                        },
                    )

                    if (
                        result.scalar_one_or_none()
                        is not None
                    ):
                        inserted += 1

            if (
                not records
                or page >= int(
                    payload.get("total_pages", 1)
                )
            ):
                break

        status = "ok"

    except Exception as exc:
        error = str(exc)[:1000]
        raise

    finally:
        try:
            if run_id is not None:
                with engine.begin() as conn:
                    conn.execute(
                        text("""
                            UPDATE public.regulatory_poll_runs
                            SET finished_at = now(),
                                status = :status,
                                discovered_count = :count,
                                error = :error
                            WHERE id = :id
                        """),
                        {
                            "status": status,
                            "count": inserted,
                            "error": error,
                            "id": run_id,
                        },
                    )
        finally:
            engine.dispose()

    print(
        f"Federal Register FinCEN poll complete: "
        f"{inserted} new records"
    )


# Bounded federal discovery for the five additional pilot industries.
# This is publication intake, not a legal applicability decision.
PILOT_SOURCE = "federal_register_industry_pilot"
# Separate run ledger for the rule-focused pilot, with the same canonical document source.
PILOT_POLL_SOURCE = "federal_register_industry_rules_pilot"
PILOT_AGENCIES = (
    ("occupational-safety-and-health-administration", "Occupational Safety and Health Administration"),
    ("mine-safety-and-health-administration", "Mine Safety and Health Administration"),
    ("centers-for-medicare-medicaid-services", "Centers for Medicare & Medicaid Services"),
    ("food-and-drug-administration", "Food and Drug Administration"),
    ("pipeline-and-hazardous-materials-safety-administration", "Pipeline and Hazardous Materials Safety Administration"),
    ("environmental-protection-agency", "Environmental Protection Agency"),
    ("federal-energy-regulatory-commission", "Federal Energy Regulatory Commission"),
)
MAX_TEXT_BYTES = 240000


def pilot_document(doc, expected_slug, expected_name, today):
    import re
    from urllib.parse import urlsplit
    from datetime import date
    number = doc.get("document_number", "")
    title = doc.get("title", "")
    if not isinstance(number, str) or not re.fullmatch(r"[0-9]{4}-[0-9]+", number):
        raise ValueError("invalid_document_number")
    if not isinstance(title, str) or not title.strip() or len(title) > 2000:
        raise ValueError("invalid_title")
    published = date.fromisoformat(doc["publication_date"])
    if published > today or doc.get("type") not in ("Rule", "Proposed Rule", "Notice"):
        raise ValueError("invalid_publication")
    agencies = doc.get("agencies")
    if not isinstance(agencies, list) or not any(
        isinstance(a, dict) and a.get("slug") == expected_slug and a.get("name") == expected_name
        for a in agencies
    ):
        raise ValueError("agency_not_verified")
    names = sorted({a["name"] for a in agencies if isinstance(a, dict) and isinstance(a.get("name"), str) and a["name"]})
    html = doc["html_url"]
    raw = doc["raw_text_url"]
    for url in (html, raw):
        u = urlsplit(url)
        if u.scheme != "https" or u.netloc != "www.federalregister.gov" or u.query or u.fragment:
            raise ValueError("invalid_source_url")
    stamp = published.strftime("%Y/%m/%d")
    if not urlsplit(html).path.startswith("/documents/" + stamp + "/" + number + "/"):
        raise ValueError("html_identity_mismatch")
    if urlsplit(raw).path != "/documents/full_text/text/" + stamp + "/" + number + ".txt":
        raise ValueError("text_identity_mismatch")
    return number, title, published, names, html, raw


def pilot_fetch_text(url, number):
    import re
    from html.parser import HTMLParser

    class PreformattedText(HTMLParser):
        def __init__(self):
            super().__init__(convert_charrefs=True)
            self.depth = 0
            self.blocks = []
        def handle_starttag(self, tag, attrs):
            if tag == "pre":
                if self.depth == 0:
                    self.blocks.append([])
                self.depth += 1
        def handle_endtag(self, tag):
            if tag == "pre" and self.depth:
                self.depth -= 1
        def handle_data(self, data):
            if self.depth:
                self.blocks[-1].append(data)

    with requests.get(url, timeout=(10, 25), stream=True, allow_redirects=False) as response:
        if response.status_code != 200:
            raise RuntimeError("text_http_" + str(response.status_code))
        chunks = bytearray()
        for chunk in response.iter_content(16384):
            chunks.extend(chunk)
            if len(chunks) > MAX_TEXT_BYTES:
                raise ValueError("document_exceeds_pilot_limit")
    body = bytes(chunks).decode("utf-8-sig", errors="strict")
    if body.lstrip().lower().startswith(("<html", "<!doctype", "<?xml")):
        parser = PreformattedText()
        parser.feed(body)
        parser.close()
        if len(parser.blocks) != 1 or parser.depth:
            raise ValueError("invalid_preformatted_document")
        body = "".join(parser.blocks[0])
    if len(body.strip()) < 100 or "\x00" in body:
        raise ValueError("invalid_plain_text")
    if not re.search(r"Federal Register", body[:4000], re.I) or not re.search(
        r"FR\s+Doc(?:ument)?\s*(?:No\.?\s*:?\s*)?" + re.escape(number) + r"(?![0-9])", body, re.I
    ):
        raise ValueError("document_identity_not_confirmed")
    return body


def pilot_error_code(exc):
    # Only known validation labels, never exception strings containing URLs or secrets.
    allowed = {"invalid_document_number", "invalid_title", "invalid_publication", "agency_not_verified",
        "invalid_source_url", "html_identity_mismatch", "text_identity_mismatch",
        "document_exceeds_pilot_limit", "invalid_preformatted_document", "invalid_plain_text",
        "document_identity_not_confirmed", "invalid_discovery_response", "unexpected_rule_filter_result"}
    value = str(exc)
    if value in allowed or (value.startswith(("text_http_", "discovery_http_")) and value.rsplit("_",1)[-1].isdigit()):
        return value
    return type(exc).__name__

def poll_industry_pilots():
    import hashlib
    from datetime import date
    engine = create_engine(os.environ["DATABASE_URL"], pool_pre_ping=True)
    run_id = None
    discovered = attempted = inserted = duplicates = failed = 0
    errors = []
    today = datetime.now(timezone.utc).date()
    try:
        with engine.begin() as conn:
            conn.execute(text("SELECT pg_advisory_xact_lock(719023, 9)"))
            conn.execute(text("""UPDATE public.regulatory_poll_runs SET status='error',finished_at=now(),error='worker_timeout'
                WHERE source=:source AND status='running' AND started_at<now()-interval '20 minutes'"""), {"source": PILOT_POLL_SOURCE})
            if conn.execute(text("""SELECT 1 FROM public.regulatory_poll_runs WHERE source=:source AND
                 (status='running' OR (status='ok' AND started_at>=date_trunc('day',now(),'UTC'))
                  OR (status='error' AND (error LIKE '%text_http_429%' OR error LIKE '%discovery_http_429%')
                      AND coalesce(finished_at,started_at)>now()-interval '24 hours')) LIMIT 1"""), {"source": PILOT_POLL_SOURCE}).first():
                return
            run_id = conn.execute(text("INSERT INTO public.regulatory_poll_runs(source,status) VALUES(:source,'running') RETURNING id"), {"source": PILOT_POLL_SOURCE}).scalar_one()
        for slug, name in PILOT_AGENCIES:
            try:
                response = requests.get(API, params={
                    "conditions[agencies][]": slug,
                    "conditions[type][]": "RULE",
                    "conditions[publication_date][gte]": (today-timedelta(days=365)).isoformat(),
                    "conditions[publication_date][lte]": today.isoformat(),
                    "per_page": 30, "order": "newest",
                    "fields[]": ["document_number","title","html_url","raw_text_url","publication_date","type","agencies","citation","effective_on","pdf_url"],
                }, timeout=(10,25), allow_redirects=False)
                if response.status_code != 200:
                    raise RuntimeError("discovery_http_" + str(response.status_code))
                payload = response.json()
                records = payload.get("results", [] if payload.get("count")==0 else None)
                if not isinstance(records,list):
                    raise ValueError("invalid_discovery_response")
                discovered += len(records)
                # At most one new document per agency per run, and two text downloads per agency.
                downloads = 0
                for doc in records[:30]:
                    try:
                        if doc.get("type") != "Rule":
                            raise ValueError("unexpected_rule_filter_result")
                        number,title,published,names,html,raw = pilot_document(doc,slug,name,today)
                        with engine.begin() as conn:
                            exists = conn.execute(text("""SELECT 1 FROM public.regulatory_documents
                                WHERE document_number=:number LIMIT 1"""),{"number":number}).first()
                        if exists:
                            duplicates += 1
                            continue
                        if downloads >= 2:
                            break
                        downloads += 1
                        attempted += 1
                        body = pilot_fetch_text(raw, number)
                        digest = hashlib.sha256(body.encode("utf-8")).hexdigest()
                        effective = doc.get("effective_on")
                        if effective:
                            effective = date.fromisoformat(effective)
                        with engine.begin() as conn:
                            conn.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:number,719023))"),{"number":number})
                            if conn.execute(text("SELECT 1 FROM public.regulatory_documents WHERE document_number=:number LIMIT 1"),{"number":number}).first():
                                duplicates += 1
                                continue
                            event = conn.execute(text("""INSERT INTO public.regulatory_events(source,source_id,title,url,publication_date,document_type,raw_metadata)
                                VALUES(:source,:number,:title,:html,:published,:kind,CAST(:metadata AS jsonb))
                                ON CONFLICT(source,source_id) DO NOTHING RETURNING id"""),
                                {"source":PILOT_SOURCE,"number":number,"title":title,"html":html,"published":published,"kind":doc["type"],"metadata":json.dumps(doc)}).scalar_one_or_none()
                            if event is None:
                                event = conn.execute(text("SELECT id FROM public.regulatory_events WHERE source=:source AND source_id=:number"),{"source":PILOT_SOURCE,"number":number}).scalar_one()
                            result = conn.execute(text("""INSERT INTO public.regulatory_documents(regulatory_event_id,document_number,title,document_type,citation,agencies,publication_date,effective_date,official_url,full_text_url,document_text,raw_metadata,content_sha256)
                                VALUES(:event,:number,:title,:kind,:citation,CAST(:agencies AS jsonb),:published,:effective,:html,:raw,:body,CAST(:metadata AS jsonb),:digest)
                                ON CONFLICT(regulatory_event_id,content_sha256) DO NOTHING RETURNING id"""),
                                {"event":event,"number":number,"title":title,"kind":doc["type"],"citation":doc.get("citation"),"agencies":json.dumps(names),"published":published,"effective":effective,"html":html,"raw":raw,"body":body,"metadata":json.dumps(doc),"digest":digest}).scalar_one_or_none()
                            if result is not None:
                                inserted += 1
                            else:
                                duplicates += 1
                        break
                    except Exception as exc:
                        failed += 1
                        code = pilot_error_code(exc)
                        errors.append(slug + ":" + code)
                        if code in ("text_http_429", "discovery_http_429"):
                            print("Industry pilot intake paused: source rate limit; 24-hour cooldown")
                            return
                        continue
            except Exception as exc:
                failed += 1
                code = pilot_error_code(exc)
                errors.append(slug + ":" + code)
                if code in ("text_http_429", "discovery_http_429"):
                    print("Industry pilot intake paused: source rate limit; 24-hour cooldown")
                    return
        print("Industry pilot intake: discovered=%s attempted=%s inserted=%s duplicates=%s failed=%s" % (discovered,attempted,inserted,duplicates,failed))
    finally:
        try:
            if run_id is not None:
                with engine.begin() as conn:
                    conn.execute(text("""UPDATE public.regulatory_poll_runs SET finished_at=now(),status=:status,
                        discovered_count=:discovered,attempted_count=:attempted,inserted_count=:inserted,
                        duplicate_count=:duplicates,failed_count=:failed,error=:error WHERE id=:id"""),
                        {"id":run_id,"status":"error" if failed else "ok","discovered":discovered,"attempted":attempted,"inserted":inserted,"duplicates":duplicates,"failed":failed,"error":(";".join(errors)[:900] if errors else None)})
        finally:
            engine.dispose()


if __name__ == "__main__":
    # Preserve banking discovery; industry intake has a separate run ledger.
    try:
        poll()
    finally:
        poll_industry_pilots()
    
