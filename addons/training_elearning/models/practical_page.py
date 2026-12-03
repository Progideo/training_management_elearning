"""What the learner's practical page shows: state, criteria, submissions and the latest feedback."""

from odoo import api, models
from odoo.tools import format_datetime


def duration(hours):
    """(hours, minutes) of an estimated duration, or None when it is not set."""
    minutes = round((hours or 0) * 60)
    return divmod(minutes, 60) if minutes > 0 else None


class PracticalPage(models.AbstractModel):
    _inherit = "training.elearning.practical.service"

    @api.private
    def _page(self, member, slide, task):
        """Values of the learner's practical page; the caller has authorized the context."""
        env = self.env
        tz = env.user.tz or "UTC"
        when = lambda value, fmt: format_datetime(env, value, tz=tz, dt_format=fmt)  # noqa: E731
        human = task.criterion == "human"
        rows = (
            env["training.elearning.submission"]
            .sudo()
            .search(
                [("membership_id", "=", member.id), ("slide_id", "=", slide.id)],
                order="received_at,id",
            )
        )
        queue = (
            env["training.elearning.review.queue"]
            .sudo()
            .search(
                [("membership_id", "=", member.id), ("slide_id", "=", slide.id)],
                limit=1,
            )
        )
        submissions = []
        for number, row in enumerate(rows, start=1):
            current = bool(queue and queue.submission_id == row)
            if row.review_id:
                status = "validated" if row.review_id.outcome == "validated" else "revision"
            elif not human:
                status = "received"
            elif current:
                status = "pending" if queue.state == "pending" else "delivery"
            else:
                status = "replaced"
            submissions.append(
                {
                    "id": row.id,
                    "number": number,
                    "received": when(row.received_at, "EEE d MMM · HH:mm"),
                    "status": status,
                    "files": [{"id": f.id, "name": f.name} for f in row.payload_id.file_ids],
                }
            )
        submissions.reverse()
        review = queue.review_id if queue else env["training.elearning.review"]
        if not review:
            review = next((row.review_id for row in reversed(rows) if row.review_id), review)
        item = next((i for i in member._learning_plan()["slides"] if i["id"] == slide.id), None)
        status = env["training.elearning.service"]._item_status(member, item) if item else {}
        if task.criterion == "self":
            state = "done" if status.get("complete") else "todo"
        elif not human:
            state = "received" if rows else "todo"
        else:
            state = queue.state if queue else "todo"
        chapters = env["training.elearning.service"]._chapters(member)
        chapter = next((c for c in chapters if any(i["id"] == slide.id for i in c["items"])), None)
        extensions = ", ".join(e.strip().upper() for e in (task.upload_extensions or "").split(",") if e.strip())
        return {
            "kind": task.criterion,
            "state": state,
            "duration": duration(task.estimated_hours),
            "review_days": (item or {}).get("review_days", 5) if human else 0,
            "course_title": member.channel_id.sudo().training_course_id.name or member.channel_id.name,
            # No chapter in the breadcrumb of a course without sections.
            "chapter": chapter if chapter and len(chapters) > 1 else None,
            "chapter_key": chapter["key"] if chapter else "",
            "courses_url": "/my/trainings" if "training.enrollment" in env else "/my/learning",
            "criteria": [
                {"number": n, "text": c.description, "required": c.required}
                for n, c in enumerate(task.rubric_ids.sorted("sequence"), start=1)
            ]
            if human
            else [],
            "extensions": extensions,
            "submissions": submissions,
            "review": {
                "validated": review.outcome == "validated",
                "published": when(review.published_at, "d MMMM y"),
                "feedback": review.feedback,
                "results": review.rubric_results or [],
            }
            if review
            else None,
            "due": when(queue.due_at, "d MMMM") if queue and queue.state == "pending" else "",
            "revision_until": when(queue.revision_until, "d MMMM y")
            if queue and queue.revision_until and queue._revision_open()
            else "",
            "declared": bool(status.get("complete")),
            "deposit_closed": human and self._deposit_closed(member, slide),
        }
