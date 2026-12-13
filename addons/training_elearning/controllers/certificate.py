"""Personal certificate consent/PDF routes and an intentionally tiny public projection."""

from odoo import http
from odoo.http import request
from odoo.exceptions import AccessError, MissingError, ValidationError, LockError
from odoo.http.stream import content_disposition
from odoo.tools import format_datetime
from .portal import private
from ..models.certificate import staff


def certificate_service():
    return request.env["training.elearning.certificate.service"]


def origin(record):
    """Course or path page of a certificate or consent: where the holder asked for it (5 December 2026)."""
    record = record.sudo()
    if record.membership_id:
        return "/my/learning/%s" % record.membership_id.id
    if record.registration_id:
        return "/my/learning-paths/%s" % record.registration_id.id
    return "/my/learning-certificates"


class CertificatePortal(http.Controller):
    @http.route("/my/learning-certificates", type="http", auth="user", website=True, methods=["GET"])
    def workspace(self, **kw):
        if "training.enrollment" in request.env:
            # With Training Management, certificates stay in each course page (5 December 2026):
            # no separate list next to « My courses ».
            return request.redirect("/my/trainings#courses_online", code=303)
        documents = certificate_service()._list()
        for document in documents:
            document["issued_at"] = format_datetime(request.env, document["issued_at"], tz=request.env.user.tz or "UTC", dt_format="short")
        return private(
            request.render(
                "training_elearning.certificates",
                {
                    "documents": documents,
                    "consents": certificate_service()._consents(),
                    "timezone": request.env.user.tz or "UTC",
                },
            )
        )

    @http.route("/my/learning-certificates/prepare", type="http", auth="user", website=True, methods=["POST"])
    def prepare(self, **post):
        try:
            consent = certificate_service()._prepare(
                **{key: int(post.get(key) or 0) for key in ("membership_id", "registration_id", "reactivation_id")}
            )
            # No preview to accept (29 November 2026): asking sends the certificate
            # when the conditions are met, and returns to the page it was asked from.
            certificate_service()._own_consent(consent.id)._decide(True)
            return private(request.redirect(origin(consent), code=303))
        except (AccessError, MissingError):
            raise request.not_found() from None
        except (ValueError, ValidationError, LockError):
            return private(
                request.make_response(
                    "L’attestation ne peut pas être délivrée. Actualisez la page du cours.", status=400
                )
            )

    @http.route(
        "/my/learning-certificates/consent/<int:consent_id>", type="http", auth="user", website=True, methods=["GET"]
    )
    def preview(self, consent_id, **kw):
        try:
            # Former preview links lead to the course or path page, where the certificate is.
            return private(request.redirect(origin(certificate_service()._own_consent(consent_id)), code=303))
        except (AccessError, MissingError):
            raise request.not_found() from None

    @http.route(
        "/my/learning-certificates/consent/<int:consent_id>/decide",
        type="http",
        auth="user",
        website=True,
        methods=["POST"],
    )
    def decide(self, consent_id, **post):
        try:
            if post.get("decision") not in ("accept", "refuse"):
                raise ValidationError(request.env._("Choose an explicit decision"))
            consent = certificate_service()._own_consent(consent_id)
            consent._decide(post["decision"] == "accept")
            member = consent.sudo().membership_id
            if consent.sudo().certificate_id and member:
                return private(request.redirect("/my/learning/%s" % member.id))
            return private(request.redirect("/my/learning-certificates/consent/%s" % consent_id))
        except (AccessError, MissingError):
            raise request.not_found() from None
        except (ValidationError, LockError):
            return private(
                request.make_response(
                    "Cette décision ne peut pas être enregistrée. Préparez une nouvelle prévisualisation.", status=400
                )
            )

    @http.route(
        "/my/learning-certificates/<int:document_id>/file", type="http", auth="user", website=True, methods=["GET"]
    )
    def file(self, document_id, **kw):
        try:
            document = certificate_service()._own_document(document_id)
            return private(
                request.make_response(
                    document.pdf.content,
                    headers=[
                        ("Content-Type", "application/pdf"),
                        ("Content-Disposition", content_disposition("attestation-%s.pdf" % document.reference)),
                    ],
                )
            )
        except (AccessError, MissingError):
            raise request.not_found() from None

    @http.route("/training/learning-certificates/<int:document_id>/file", type="http", auth="user", methods=["GET"])
    def staff_file(self, document_id, **kw):
        try:
            document = request.env["training.elearning.certificate"].browse(document_id).exists()
            staff(document)
            return private(
                request.make_response(
                    document.pdf.content,
                    headers=[
                        ("Content-Type", "application/pdf"),
                        ("Content-Disposition", content_disposition("attestation-%s.pdf" % document.reference)),
                    ],
                )
            )
        except (AccessError, MissingError):
            raise request.not_found() from None

    @http.route(
        "/my/learning-certificates/<int:document_id>/disable", type="http", auth="user", website=True, methods=["POST"]
    )
    def disable(self, document_id, **post):
        try:
            document = certificate_service()._own_document(document_id)
            document._disable_public("Holder requested public verification deactivation", owner=True)
            return private(request.redirect(origin(document), code=303))
        except (AccessError, MissingError):
            raise request.not_found() from None

    @http.route(
        "/learning/certificates/<string:token>",
        type="http",
        auth="public",
        website=True,
        methods=["GET"],
        sitemap=False,
    )
    def public(self, token, **kw):
        response = request.render(
            "training_elearning.certificate_verification", {"verification": certificate_service()._public(token)}
        )
        response.headers["X-Robots-Tag"] = "noindex, nofollow, noarchive"
        return private(response)
