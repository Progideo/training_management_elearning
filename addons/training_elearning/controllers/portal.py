"""Private native lessons; all content and declarations recheck the owned grant."""

import re
from urllib.parse import quote, urlsplit
from lxml import html
from markupsafe import Markup
from odoo import http, fields
from odoo.exceptions import AccessError, MissingError
from odoo.http import request
from odoo.http.stream import content_disposition
from odoo.tools import html_sanitize, format_datetime, is_html_empty


def private(response):
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


def article_content(slide, membership_id):
    # Use native HTML sanitation, including the stricter attribute/form policy.
    # Native attachment URLs are never passed through as bearer access links.
    root = html.fragment_fromstring(
        html_sanitize(slide.html_content or "", sanitize_attributes=True, sanitize_form=True), create_parent="div"
    )
    for node in root.xpath(".//img"):
        path = urlsplit(node.get("src", "")).path
        match = re.fullmatch(r"/web/image/(\d+)(?:-[a-fA-F0-9]+)?(?:/[^/]*)?", path)
        file = (
            request.env["ir.attachment"].sudo().browse(int(match[1])).exists()
            if match
            else request.env["ir.attachment"]
        )
        if (
            not file
            or file.res_model != "slide.slide"
            or file.res_id != slide.id
            or file.mimetype not in ("image/png", "image/jpeg", "image/gif", "image/webp")
        ):
            node.drop_tree()
        else:
            node.set("src", "/my/learning/%s/activities/%s/images/%s" % (membership_id, slide.id, file.id))
            node.attrib.pop("srcset", None)
    # A lesson may link elsewhere, but cannot embed an external form or frame.
    for node in root.xpath(".//iframe|.//form|.//object|.//embed|.//video|.//audio|.//source"):
        node.drop_tree()
    return Markup(html.tostring(root, encoding="unicode"))


class Portal(http.Controller):
    @http.route("/my/learning", type="http", auth="user", website=True, methods=["GET"])
    def workspace(self, **kw):
        if "training.enrollment" in request.env:
            # With Training Management, « My courses » lists the online courses too.
            return request.redirect("/my/trainings#courses_online", code=303)
        candidates = (
            request.env["slide.channel.partner"]
            .sudo()
            .search(
                [("learning_user_id", "=", request.env.uid), ("learning_state", "=", "active"), ("active", "=", True)]
            )
        )
        allowed = candidates.browse()
        for member in candidates:
            try:
                request.env["training.elearning.service"]._membership(member.id, history=True)
                allowed |= member
            except AccessError:
                continue
        return private(request.render("training_elearning.workspace", {"memberships": allowed}))

    @http.route("/my/learning/<int:membership_id>", type="http", auth="user", website=True, methods=["GET"])
    def course(self, membership_id, chapter=None, **kw):
        try:
            service = request.env["training.elearning.service"].with_context(learning_chapters={})
            member = service._membership(membership_id, history=True)
            chapters = service._chapters(member)
            for row in chapters:
                for item in row["items"]:
                    item["available"] = False
                    if not row["locked"]:
                        try:
                            if item["kind"] == "task":
                                request.env["training.elearning.practical.service"]._context(member.id, item["id"])
                            else:
                                service._activity(member.id, item["id"])
                            item["available"] = True
                        except AccessError:
                            pass
                    item["url"] = service._activity_url(member, item)
                    # After the access ends, the chapters still lead to the learner's own
                    # work and scores (the separate history page was retired on 5 December 2026).
                    item["entries"] = (
                        [entry for entry in service._history_entries(member, item) if entry.get("url")]
                        if not item["available"]
                        else []
                    )
            current = next((c for c in chapters if not c["done"] and not c["locked"]), chapters[-1] if chapters else None)
            shown = next((c for c in chapters if c["key"] == chapter and not c["locked"]), current)
            position = chapters.index(shown) if shown else 0
            following = chapters[position + 1] if shown and position + 1 < len(chapters) else None
            resume = next((i for i in current["items"] if not i["done"] and i["available"]), None) if current else None
            tz = request.env.user.tz or "UTC"
            company = member.channel_id.sudo().learning_company_id or request.env.company
            # The course title, without the edition named in the eLearning channel.
            title = member.channel_id.sudo().training_course_id.name or member.channel_id.name

            return private(
                request.render(
                    "training_elearning.course",
                    {
                        "member": member,
                        "chapters": chapters,
                        "chapter": shown,
                        "current": current,
                        "previous": chapters[position - 1] if shown and position > 0 else None,
                        "following": following,
                        "resume": resume,
                        "path": self._course_path(member),
                        # « My courses » belongs to Training Management when it is installed.
                        "courses_url": "/my/trainings" if "training.enrollment" in request.env else "/my/learning",
                        "progress": member._learning_progress(),
                        "title": title,
                        # Issued on consent: the holder downloads it from the course page.
                        "certificate": request.env["training.elearning.certificate"].sudo().search(
                            [("state", "=", "valid"), ("user_id", "=", request.env.user.id),
                             ("membership_id", "=", member.id)],
                            order="id desc",
                            limit=1,
                        ),
                        # Progression follows the chapters: consulted, submitted or attempted.
                        "page_percentage": service._chapter_progress(member),
                        "done_chapters": len([c for c in chapters if c["done"] and not c["final"]]),
                        "chapter_count": len([c for c in chapters if not c["final"]]),
                        "expired": member.learning_ends_at <= fields.Datetime.now(),
                        "access_ends_at": format_datetime(
                            request.env, member.learning_ends_at, tz=tz, dt_format="d MMMM y"
                        ),
                        "contact_email": company.email or "",
                        "contact_url": "mailto:%s?subject=%s" % (company.email, quote(title or ""))
                        if company.email
                        else False,
                        "timezone": tz,
                    },
                )
            )
        except (AccessError, MissingError):
            raise request.not_found() from None

    @staticmethod
    def _course_path(member):
        """Learning path this course belongs to for the person, with its modules."""
        items = request.env["training.elearning.path.item"].sudo().search([("membership_id", "=", member.id)])
        for registration in items.registration_id:
            try:
                data = request.env["training.elearning.path.service"]._view(registration.id)
            except (AccessError, MissingError):
                continue
            rows = data["summary"]["rows"]
            index = next((n for n, row in enumerate(rows, start=1) if row["member"] == member.id), 0)
            return {
                "name": data["name"],
                "url": "/my/learning-paths/%s" % registration.id,
                "index": index,
                "count": len(rows),
                "modules": [dict(row, current=row["member"] == member.id) for row in rows],
            }
        return False

    @http.route("/my/learning/<int:membership_id>/history", type="http", auth="user", website=True, methods=["GET"])
    def history(self, membership_id, **kw):
        # « My learning history » retired (5 December 2026): the learner finds every
        # activity in the chapters of the course page, which stays open after the access ends.
        try:
            member = request.env["training.elearning.service"]._membership(membership_id, history=True)
        except (AccessError, MissingError):
            raise request.not_found() from None
        return private(request.redirect("/my/learning/%s" % member.id, code=303))

    @staticmethod
    def _duration(hours):
        """Reading or viewing time of a lesson, as people say it."""
        minutes = round((hours or 0) * 60)
        if minutes <= 0:
            return False
        if minutes < 60:
            return "%s min" % minutes
        return "%s h %02d" % (minutes // 60, minutes % 60) if minutes % 60 else "%s h" % (minutes // 60)

    @staticmethod
    def _activity_frame(member, slide_id):
        """Where an activity stands in its course: chapter, neighbours and the chapter's activities."""
        service = request.env["training.elearning.service"].with_context(learning_chapters={})
        chapters = service._chapters(member)
        flat = [(chapter, item) for chapter in chapters for item in chapter["items"]]
        index = next(n for n, (_chapter, item) in enumerate(flat) if item["id"] == slide_id)
        chapter, item = flat[index]

        def available(row, entry):
            if row["locked"]:
                return False
            try:
                if entry["kind"] == "task":
                    request.env["training.elearning.practical.service"]._context(member.id, entry["id"])
                else:
                    service._activity(member.id, entry["id"])
            except AccessError:
                return False
            return True

        def chapter_label(row):
            return "Évaluation finale" if row["final"] else "Chapitre %s · %s" % (row["number"], row["name"])

        def neighbour(position):
            if not 0 <= position < len(flat):
                return False
            row, entry = flat[position]
            return {
                "label": entry["title"] if row is chapter else chapter_label(row),
                "url": service._activity_url(member, entry),
                "open": available(row, entry),
            }

        items = []
        for entry in chapter["items"]:
            if entry["id"] == slide_id:
                state = "Terminé" if entry["done"] else "En cours"
            elif entry["done"]:
                state = "Terminé"
            elif not entry["required"]:
                state = "Facultatif"
            else:
                state = "À faire"
            items.append(
                dict(
                    entry,
                    current=entry["id"] == slide_id,
                    state=state,
                    url=service._activity_url(member, entry) if available(chapter, entry) else False,
                )
            )
        remaining = [i for i in chapter["items"] if i["required"] and not i["done"]]
        title = member.channel_id.sudo().training_course_id.name or member.channel_id.name
        company = member.channel_id.sudo().learning_company_id or request.env.company
        return {
            "course_title": title,
            "courses_url": "/my/trainings" if "training.enrollment" in request.env else "/my/learning",
            "chapter": chapter,
            "chapter_label": chapter_label(chapter),
            "chapter_count": len([c for c in chapters if not c["final"]]),
            "chapter_items": items,
            "position": chapter["items"].index(item) + 1,
            "previous": neighbour(index - 1),
            "next": neighbour(index + 1),
            # The person learns when this activity is the one left before the chapter is done.
            "last_to_do": len(remaining) == 1 and remaining[0]["id"] == slide_id,
            "contact_email": company.email or "",
            "contact_url": "mailto:%s?subject=%s" % (company.email, quote(title or "")) if company.email else False,
        }

    @http.route(
        "/my/learning/<int:membership_id>/activities/<int:slide_id>",
        type="http",
        auth="user",
        website=True,
        methods=["GET"],
    )
    def activity(self, membership_id, slide_id, done=None, **kw):
        try:
            service = request.env["training.elearning.service"]
            member, slide, item = service._activity(membership_id, slide_id)
            if item["kind"] not in ("article", "pdf", "video"):
                raise request.not_found()
            video = local_video = False
            if item["kind"] == "video" and slide._learning_video_mimetype():
                local_video = "/my/learning/%s/activities/%s/video" % (member.id, slide.id)
            elif item["kind"] == "video":
                if slide.video_source_type == "youtube" and re.fullmatch(r"[A-Za-z0-9_-]+", slide.youtube_id or ""):
                    video = "https://www.youtube-nocookie.com/embed/%s" % slide.youtube_id
                elif slide.video_source_type == "vimeo" and re.fullmatch(r"\d+", slide.vimeo_id or ""):
                    video = "https://player.vimeo.com/video/%s" % slide.vimeo_id
            pdf_url = "/my/learning/%s/activities/%s/pdf" % (member.id, slide.id)
            return private(
                request.render(
                    "training_elearning.activity",
                    {
                        "member": member,
                        "slide": slide,
                        "item": item,
                        "content": article_content(slide, member.id) if item["kind"] == "article" else False,
                        "video": video,
                        "local_video": local_video,
                        "video_host": "YouTube" if slide.video_source_type == "youtube" else "Vimeo",
                        "about": html_sanitize(slide.description)
                        if item["kind"] == "video" and not is_html_empty(slide.description)
                        else False,
                        "pdf_url": pdf_url,
                        # Odoo's own PDF.js viewer, served from the same origin as the private file.
                        "pdf_viewer": "/web/static/lib/pdfjs/web/viewer.html?file=%s" % quote(pdf_url, safe=""),
                        "duration": self._duration(slide.completion_time),
                        "status": service._item_status(member, item),
                        "just_done": bool(done),
                        **self._activity_frame(member, slide.id),
                    },
                )
            )
        except (AccessError, MissingError):
            raise request.not_found() from None

    @http.route(
        "/my/learning/<int:membership_id>/activities/<int:slide_id>/complete",
        type="http",
        auth="user",
        methods=["POST"],
    )
    def complete(self, membership_id, slide_id, **post):
        try:
            request.env["training.elearning.service"]._declare(membership_id, slide_id)
            # The person stays on the activity: the next one is a click away.
            return private(request.redirect("/my/learning/%s/activities/%s?done=1" % (membership_id, slide_id)))
        except (AccessError, MissingError):
            raise request.not_found() from None

    @http.route(
        "/my/learning/<int:membership_id>/activities/<int:slide_id>/pdf", type="http", auth="user", methods=["GET"]
    )
    def pdf(self, membership_id, slide_id, **kw):
        try:
            _member, slide, item = request.env["training.elearning.service"]._activity(membership_id, slide_id)
            if item["kind"] != "pdf" or not slide.binary_content:
                raise request.not_found()
            return private(
                request.make_response(
                    slide.binary_content.content,
                    headers=[
                        ("Content-Type", "application/pdf"),
                        ("Content-Disposition", content_disposition(slide.learning_filename or "%s.pdf" % slide.name)),
                    ],
                )
            )
        except (AccessError, MissingError):
            raise request.not_found() from None

    @http.route(
        "/my/learning/<int:membership_id>/activities/<int:slide_id>/video", type="http", auth="user", methods=["GET"]
    )
    def local_video(self, membership_id, slide_id, **kw):
        # #98: a local video file, read only through the private access of its learner.
        try:
            _member, slide, item = request.env["training.elearning.service"]._activity(membership_id, slide_id)
            mimetype = slide._learning_video_mimetype() if item["kind"] == "video" else False
            if not mimetype:
                raise request.not_found()
            return private(
                request.make_response(
                    slide.sudo().learning_video_file.content,
                    headers=[("Content-Type", mimetype), ("Content-Disposition", "inline")],
                )
            )
        except (AccessError, MissingError):
            raise request.not_found() from None

    @http.route(
        "/my/learning/<int:membership_id>/activities/<int:slide_id>/images/<int:file_id>",
        type="http",
        auth="user",
        methods=["GET"],
    )
    def image(self, membership_id, slide_id, file_id, **kw):
        try:
            _member, slide, item = request.env["training.elearning.service"]._activity(membership_id, slide_id)
            file = request.env["ir.attachment"].sudo().browse(file_id).exists()
            reference = r"/web/image/%s(?:-[a-fA-F0-9]+)?(?:[/?\"'])" % file_id
            if (
                item["kind"] != "article"
                or not file
                or file.res_model != "slide.slide"
                or file.res_id != slide.id
                or not re.search(reference, slide.html_content or "")
                or file.mimetype not in ("image/png", "image/jpeg", "image/gif", "image/webp")
            ):
                raise request.not_found()
            return private(request.make_response(file.raw.content, headers=[("Content-Type", file.mimetype)]))
        except (AccessError, MissingError):
            raise request.not_found() from None
