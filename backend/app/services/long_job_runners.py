"""Step handlers for durable long jobs.

These handlers reuse the existing Builder and Researcher services. A finished
step is never called again; a resume starts at the next unfinished step.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from app.services.long_jobs import LongJobStore, start_job_thread

Handler = Callable[[dict[str, Any], dict[str, Any]], Any]


def _gateway_for(job_user_id: str, app: Any, gateway: Any) -> Any:
    if gateway is not None:
        return gateway
    from app.services.sale_watch import build_gateway_for_user

    return build_gateway_for_user(app, job_user_id)


def _site_lesson_context(path: Path, user_id: str, meta: dict[str, Any]):
    from app.services.site_review import SiteLessonStore, resolve_customer, site_type_for

    preset = str(meta.get("preset") or "")
    vibe = str(meta.get("vibe") or "")
    kind = str(meta.get("kind") or "site")
    _site_type, site_type_key = site_type_for(
        {"preset": preset, "vibe": vibe, "kind": kind}
    )
    _customer, customer_key = resolve_customer(
        path,
        user_id,
        {
            "source_quote_id": meta.get("source_quote_id"),
            "source_lead_id": meta.get("source_lead_id"),
        },
    )
    lessons = SiteLessonStore(path).relevant_lessons(
        user_id,
        customer_key=customer_key,
        site_type_key=site_type_key,
        limit=3,
    )
    return preset, vibe, kind, lessons


def _site_handlers(
    job_id: str,
    user_id: str,
    path: Path,
    *,
    app: Any = None,
    gateway: Any = None,
) -> dict[str, Handler]:
    from app.services.built_site_store import BuiltSiteStore
    from app.services.launch_checklist import enforce_launch_checklist
    from app.services.site_builder import (
        APP_BUILDING_RULES,
        WEBSITE_BUILDING_RULES,
        build_prompt,
        extract_html,
        extract_title,
        fallback_title,
        sanitize_site_html,
    )
    from app.services.site_guide import evaluate_guide, guide_failure_message

    store = LongJobStore(path)

    def read_step(job: dict[str, Any], step: dict[str, Any]) -> Any:
        meta = job.get("meta") or {}
        preset = str(meta.get("preset") or "")
        vibe = str(meta.get("vibe") or "")
        kind = str(meta.get("kind") or "site")
        return {
            "result": {"kind": kind, "preset": preset, "vibe": vibe},
            "summary": "Brief ready.",
        }

    def draft_step(job: dict[str, Any], step: dict[str, Any]) -> Any:
        meta = job.get("meta") or {}
        preset, vibe, kind, lessons = _site_lesson_context(path, user_id, meta)
        prompt_text = build_prompt(
            str(job.get("prompt") or ""), preset, vibe, kind=kind, lessons=lessons
        )
        context = APP_BUILDING_RULES if kind == "app" else WEBSITE_BUILDING_RULES
        requested_model = str(meta.get("model") or "").strip() or None
        from app.api.built_sites import (
            _ask_model,
            _invalid_html_error,
            _log_incomplete_html,
        )

        answer = _ask_model(
            _gateway_for(user_id, app, gateway),
            prompt_text,
            context=context,
            requested_model=requested_model,
        )
        if answer.error is not None or answer.text is None:
            raise ValueError(answer.error or "The model did not return a page.")
        html = extract_html(answer.text)
        if html is None:
            _log_incomplete_html(answer)
            raise ValueError(_invalid_html_error(answer))
        store.set_artifact(job_id, user_id, "site_html", html)
        store.update_meta(
            job_id,
            user_id,
            {"model": answer.model or "", "provider": answer.provider or ""},
        )
        kb = max(1, len(html) // 1024)
        return {
            "result": {"chars": len(html)},
            "summary": f"Page draft ready ({kb} KB).",
        }

    def pages_step(job: dict[str, Any], step: dict[str, Any]) -> Any:
        meta = job.get("meta") or {}
        kind = str(meta.get("kind") or "site")
        html = store.get_artifact(job_id, user_id, "site_html")
        if not html:
            raise ValueError("The saved page draft is missing. Delete this job and build again.")
        if kind == "site":
            html = sanitize_site_html(html, str(job.get("prompt") or ""))
        html = enforce_launch_checklist(html, kind=kind)
        store.set_artifact(job_id, user_id, "site_html", html)
        return {
            "result": {"chars": len(html)},
            "summary": "Contact and legal pages added.",
        }

    def guide_step(job: dict[str, Any], step: dict[str, Any]) -> Any:
        meta = job.get("meta") or {}
        kind = str(meta.get("kind") or "site")
        html = store.get_artifact(job_id, user_id, "site_html")
        if not html:
            raise ValueError("The saved page draft is missing. Delete this job and build again.")
        if kind == "site":
            guide = evaluate_guide(html)
            if not guide["passed"]:
                from app.api.built_sites import _repair_site_for_guide

                repaired, _repair_answer = _repair_site_for_guide(
                    _gateway_for(user_id, app, gateway),
                    html,
                    str(job.get("prompt") or ""),
                    guide["missing"],
                    requested_model=str(meta.get("model") or "").strip() or None,
                    vibe=str(meta.get("vibe") or ""),
                )
                if repaired is not None:
                    html = enforce_launch_checklist(
                        sanitize_site_html(repaired, str(job.get("prompt") or "")),
                        kind=kind,
                    )
                    guide = evaluate_guide(html)
                    store.set_artifact(job_id, user_id, "site_html", html)
                if not guide["passed"]:
                    raise ValueError(guide_failure_message(guide["missing"]))
        return {"result": {"passed": True}, "summary": "Guide check passed."}

    def save_step(job: dict[str, Any], step: dict[str, Any]) -> Any:
        meta = job.get("meta") or {}
        existing_id = str(meta.get("site_id") or "").strip()
        built_store = BuiltSiteStore(path)
        if existing_id:
            existing = built_store.get(existing_id, user_id)
            if existing is not None:
                return {
                    "result": {"site_id": existing_id, "title": existing.get("title") or ""},
                    "summary": "Site saved.",
                }
        html = store.get_artifact(job_id, user_id, "site_html")
        if not html:
            raise ValueError("The saved page draft is missing. Delete this job and build again.")
        prompt = str(job.get("prompt") or "")
        kind = str(meta.get("kind") or "site")
        preset = str(meta.get("preset") or "")
        vibe = str(meta.get("vibe") or "")
        site = built_store.create(
            prompt=prompt,
            title=extract_title(html, fallback_title(prompt, preset, kind)),
            html=html,
            model=str(meta.get("model") or ""),
            provider=str(meta.get("provider") or ""),
            kind=kind,
            vibe=vibe,
            preset=preset,
            status="ready",
            source_quote_id=meta.get("source_quote_id") or None,
            source_lead_id=meta.get("source_lead_id") or None,
            source_thread_id=meta.get("source_thread_id") or None,
            user_id=user_id,
        )
        store.update_meta(job_id, user_id, {"site_id": site["id"]})
        store.delete_artifact(job_id, user_id, "site_html")
        return {
            "result": {"site_id": site["id"], "title": site.get("title") or ""},
            "summary": "Site saved.",
        }

    return {
        "read": read_step,
        "draft": draft_step,
        "pages": pages_step,
        "guide": guide_step,
        "save": save_step,
    }


def _research_handlers(
    job_id: str, user_id: str, path: Path, *, meta: dict[str, Any]
) -> dict[str, Handler]:
    from app.services.business_foundation_store import BusinessFoundationStore
    from app.services.researcher_outreach import run_research
    from app.services.researcher_store import ResearcherStore

    def research_step(job: dict[str, Any], step: dict[str, Any]) -> Any:
        info = job.get("meta") or meta
        store = ResearcherStore(path)
        result = run_research(
            user_id,
            str(info.get("query") or job.get("prompt") or ""),
            limit=int(info.get("limit") or 5),
            database_path=path,
            store=store,
            business_store=BusinessFoundationStore(path),
        )
        weak = int(result.get("weak_found") or 0)
        created = int(result.get("created") or 0)
        existing = int(result.get("existing") or 0)
        return {
            "result": {
                "found": int(result.get("found") or 0),
                "weak_found": weak,
                "created": created,
                "existing": existing,
                "blocked": int(result.get("blocked") or 0),
            },
            "summary": (
                f"Found {weak} weak or missing websites. Added {created} new lead"
                f"{'' if created == 1 else 's'}; {existing} already saved."
            ),
        }

    return {"research": research_step}


def _contact_handlers(
    job_id: str, user_id: str, path: Path
) -> dict[str, Handler]:
    from app.services.business_foundation_store import BusinessFoundationStore
    from app.services.researcher_outreach import refresh_lead_contacts
    from app.services.researcher_store import ResearcherStore

    def contact_handler(job: dict[str, Any], step: dict[str, Any]) -> Any:
        key = str(step.get("key") or "")
        lead_id = key.split(":", 1)[1] if key.startswith("contact:") else key
        store = ResearcherStore(path)
        lead = refresh_lead_contacts(
            user_id,
            lead_id,
            database_path=path,
            store=store,
            business_store=BusinessFoundationStore(path),
        )
        emails = lead.get("emails") or ([lead.get("email")] if lead.get("email") else [])
        emails = [item for item in emails if item]
        form = bool(lead.get("contact_form_url") or lead.get("contact_page_url"))
        phones = lead.get("phones") or ([lead.get("phone")] if lead.get("phone") else [])
        phones = [item for item in phones if item]
        socials = lead.get("socials") or {}
        if emails:
            summary = f"Found {len(emails)} public email address{'es' if len(emails) != 1 else ''}."
        elif form:
            summary = "No public email found. Contact form is ready on the lead."
        elif phones:
            summary = f"No public email found. Phone: {phones[0]}."
        elif socials:
            summary = "No public email found. A social page is ready on the lead."
        else:
            summary = "No contact route found yet."
        return {
            "result": {
                "lead_id": lead_id,
                "emails": len(emails),
                "contact_form": form,
                "phones": len(phones),
            },
            "summary": summary,
        }

    return {"*": contact_handler}


def _outreach_handlers(
    job_id: str,
    user_id: str,
    path: Path,
    *,
    mailer: Callable[..., dict[str, Any]] | None = None,
) -> dict[str, Handler]:
    from app.services import agentmail_service
    from app.services.researcher_outreach import send_outreach
    from app.services.researcher_store import ResearcherStore

    jobs = LongJobStore(path)

    def send_step(job: dict[str, Any], step: dict[str, Any]) -> Any:
        key = str(step.get("key") or "")
        lead_id = key.split(":", 1)[1] if key.startswith("outreach:") else key
        store = ResearcherStore(path)
        try:
            lead = store.get_lead(user_id, lead_id)
        except LookupError:
            return {
                "result": {"lead_id": lead_id, "sent": False, "skipped": 1},
                "summary": "Skipped: this lead is no longer in the account.",
            }
        recipient = str(lead.get("email") or "").strip().lower()
        # Duplicate guard: check the job record before this step sends.
        if recipient and jobs.job_has_sent(job_id, recipient):
            return {
                "result": {
                    "lead_id": lead_id,
                    "recipient": recipient,
                    "sent": False,
                    "skipped": 1,
                    "note": "Already emailed in this job.",
                },
                "summary": "Skipped: this business was already emailed in this job.",
            }
        use_mailer = mailer
        if use_mailer is None and not agentmail_service.agentmail_configured():
            raise ValueError("AgentMail is not configured. Set AGENTMAIL_API_KEY on the server.")
        result = send_outreach(
            user_id,
            [lead_id],
            database_path=path,
            mailer=use_mailer,
            store=store,
        )
        counts = {
            "sent": int(result.get("sent") or 0),
            "queued": int(result.get("queued") or 0),
            "failed": int(result.get("failed") or 0),
            "skipped": int(result.get("skipped") or 0),
            "manual": int(result.get("manual") or 0),
            "paused": int(result.get("paused") or 0),
        }
        try:
            updated = store.get_lead(user_id, lead_id)
        except LookupError:
            updated = {}
        if counts["failed"] and not counts["sent"]:
            raise ValueError(
                str(updated.get("outreach_error") or "Nexus could not send this email.")
            )
        if counts["sent"]:
            summary = f"Sent outreach email to {recipient}."
        elif counts["skipped"]:
            summary = "Skipped: this business was already emailed."
        elif counts["manual"]:
            summary = "No public email. Contact form, phone or social page is ready."
        elif counts["queued"]:
            summary = "Queued for the next sending window."
        else:
            summary = str(result.get("note") or "Step finished.")
        return {
            "result": {
                "lead_id": lead_id,
                "recipient": recipient,
                "sent": bool(counts["sent"]),
                "counts": counts,
                "note": str(result.get("note") or ""),
                "status": str(updated.get("status") or ""),
            },
            "summary": summary,
        }

    return {"*": send_step}


def _clone_handlers(job_id: str, user_id: str, path: Path) -> dict[str, Handler]:
    def plan_step(job: dict[str, Any], step: dict[str, Any]) -> Any:
        meta = job.get("meta") or {}
        clones = meta.get("clones") or []
        count = len(clones) if isinstance(clones, list) else int(meta.get("count") or 0)
        return {
            "result": {"clones": count},
            "summary": f"Scene plan ready for {count} clone{'s' if count != 1 else ''}.",
        }

    def clone_step(job: dict[str, Any], step: dict[str, Any]) -> Any:
        key = str(step.get("key") or "")
        number = key.split(":", 1)[1] if ":" in key else "1"
        return {
            "result": {"clone": number},
            "summary": f"Clone {number} placed in the 3D scene.",
        }

    handlers: dict[str, Handler] = {"plan": plan_step}
    for step in (LongJobStore(path).get_job(job_id, user_id) or {}).get("steps", []):
        key = str(step.get("key") or "")
        if key.startswith("clone:"):
            handlers[key] = clone_step
    return handlers


def build_handlers(
    job_id: str,
    user_id: str,
    database_path: str | Path,
    *,
    app: Any = None,
    gateway: Any = None,
    mailer: Callable[..., dict[str, Any]] | None = None,
) -> dict[str, Handler]:
    path = Path(database_path)
    job = LongJobStore(path).get_job(job_id, user_id)
    if job is None:
        return {}
    kind = job["kind"]
    if kind == "site_build":
        return _site_handlers(job_id, user_id, path, app=app, gateway=gateway)
    if kind == "research_sweep":
        return _research_handlers(job_id, user_id, path, meta=job.get("meta") or {})
    if kind == "contact_sweep":
        return _contact_handlers(job_id, user_id, path)
    if kind == "outreach_batch":
        return _outreach_handlers(job_id, user_id, path, mailer=mailer)
    if kind == "clone_3d":
        return _clone_handlers(job_id, user_id, path)
    return {}


def start_job_runner(
    job_id: str,
    user_id: str,
    database_path: str | Path,
    *,
    app: Any = None,
    gateway: Any = None,
    mailer: Callable[..., dict[str, Any]] | None = None,
):
    path = Path(database_path)
    return start_job_thread(
        job_id,
        user_id,
        lambda: build_handlers(
            job_id,
            user_id,
            path,
            app=app,
            gateway=gateway,
            mailer=mailer,
        ),
        database_path=path,
    )


__all__ = ["build_handlers", "start_job_runner"]
