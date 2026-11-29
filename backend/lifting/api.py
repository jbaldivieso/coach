import datetime as dt
from collections import Counter
from datetime import date as DateType
from typing import List, Optional

from django.db import models, transaction
from django.utils import timezone
from ninja import Field, Router, Schema
from ninja.security import django_auth

from accounts.api import MessageSchema

from . import services
from .models import Exercise, Session, Template

router = Router()


# ============ Schemas ============


class SetSchema(Schema):
    weight: Optional[float] = None  # None means bodyweight
    reps: int
    done: bool = True


class ExerciseSchema(Schema):
    id: int
    title: str
    sets: List[SetSchema]
    rest_seconds: int
    comments: str
    position: int
    superset_group: Optional[int] = None


class ExerciseCreateSchema(Schema):
    title: str
    sets: List[SetSchema]
    rest_seconds: int
    comments: str = ""
    position: Optional[int] = None
    superset_group: Optional[int] = None


class ExerciseUpsertSchema(ExerciseCreateSchema):
    """An exercise in a full-session save; id is set for exercises that already exist."""

    id: Optional[int] = None


class ExerciseUpdateSchema(Schema):
    title: Optional[str] = None
    sets: Optional[List[SetSchema]] = None
    rest_seconds: Optional[int] = None
    comments: Optional[str] = None
    position: Optional[int] = None
    superset_group: Optional[int] = None


class SessionSchema(Schema):
    id: int
    title: str
    date: DateType
    comments: str
    status: str
    started_at: Optional[dt.datetime] = None
    finished_at: Optional[dt.datetime] = None
    template_id: Optional[int] = None
    exercises: List[ExerciseSchema]


class SessionCreateSchema(Schema):
    title: str
    date: DateType
    comments: str = ""


class SessionUpdateSchema(Schema):
    title: Optional[str] = None
    date: Optional[DateType] = None
    comments: Optional[str] = None


class SessionWithExercisesCreateSchema(Schema):
    """Schema for creating a session with embedded exercises."""

    title: str
    date: DateType
    comments: str = ""
    status: str = Session.STATUS_DONE
    template_id: Optional[int] = None
    exercises: List[ExerciseCreateSchema]


class SessionWithExercisesUpdateSchema(Schema):
    """Schema for saving a whole session (planned or finished) from the editor."""

    title: str
    date: DateType
    comments: str = ""
    exercises: List[ExerciseUpsertSchema]


class SessionStartSchema(Schema):
    date: Optional[DateType] = None  # the client's local "today"


class SessionFinishSchema(Schema):
    comments: Optional[str] = None


class PaginatedSessionsSchema(Schema):
    """Schema for paginated sessions response."""

    items: List[SessionSchema]
    total: int
    has_more: bool


# ============ Template Schemas ============


class TemplateSetSchema(Schema):
    """A target set. Either may be left blank for the lifter to choose on the day."""

    weight: Optional[float] = Field(
        None,
        description="Target weight in lb. Null leaves it blank: the lifter fills it in, or leaves it for bodyweight",
        json_schema_extra={"minimum": 0},
    )
    reps: Optional[int] = Field(
        None, description="Target reps. Null leaves it blank for the lifter", json_schema_extra={"minimum": 1}
    )


class TemplateExerciseSchema(Schema):
    id: int
    title: str
    sets: List[TemplateSetSchema]
    rest_seconds: int
    comments: str
    position: int
    superset_group: Optional[int] = None


class TemplateSchema(Schema):
    id: int
    title: str
    comments: str
    archived_at: Optional[dt.datetime] = None
    created_at: dt.datetime
    updated_at: dt.datetime
    exercises: List[TemplateExerciseSchema]


# The MCP tools' inputSchema comes from these. The limits are only advertised
# here, so Claude sees them; services.save_template enforces them with
# readable messages.


class TemplateExerciseInputSchema(Schema):
    title: str = Field(
        description="Exact title from list_exercises, so the exercise connects to its history",
        json_schema_extra={"maxLength": services.MAX_TITLE},
    )
    sets: List[TemplateSetSchema] = Field(
        description="The sets in order, each with its own weight and reps",
        json_schema_extra={"minItems": 1, "maxItems": services.MAX_SETS},
    )
    rest_seconds: int = Field(
        description="Rest after each set. In a superset, the first exercise's rest is the only one: "
        "it's taken after every set of either exercise",
        json_schema_extra={"minimum": 0},
    )
    comments: str = Field("", description="Notes for the lifter, carried into the session's exercise comments")
    superset_group: Optional[int] = Field(
        None,
        description="The same number on exactly 2 adjacent exercises makes them a superset: one set of "
        "each in turn, resting after each one. Both need the same number of sets. Null for a lone exercise",
    )


class TemplateInputSchema(Schema):
    title: str = Field(description="The template's name in the app", json_schema_extra={"maxLength": services.MAX_TITLE})
    comments: str = Field("", description="Becomes the note on sessions started from it")
    exercises: List[TemplateExerciseInputSchema] = Field(
        description="The exercises in the order they're done", json_schema_extra={"minItems": 1}
    )


# ============ History and Search Schemas ============


class TitleSuggestionSchema(Schema):
    title: str
    count: int
    last_date: Optional[DateType] = None


class TitleSuggestionsSchema(Schema):
    suggestions: List[TitleSuggestionSchema]


class OutingSchema(Schema):
    """One done appearance of an exercise in a finished session."""

    exercise_id: int
    session_id: int
    session_title: str
    date: DateType
    sets: List[SetSchema]
    rest_seconds: int
    comments: str


class ExerciseHistorySchema(Schema):
    title: str
    items: List[OutingSchema]
    total: int
    has_more: bool


class ExerciseTitleSchema(Schema):
    title: str


class SessionSummarySchema(Schema):
    id: int
    title: str
    date: DateType
    exercises: List[ExerciseTitleSchema] = []


class SearchResponseSchema(Schema):
    sessions: List[SessionSummarySchema]
    exercises: List[TitleSuggestionSchema]
    last_session: Optional[SessionSummarySchema] = None


# ============ Calendar Schemas ============


class SessionDateSchema(Schema):
    date: DateType
    session_id: int


class CalendarMonthSchema(Schema):
    year: int
    month: int
    sessions: List[SessionDateSchema]


class CalendarYearSchema(Schema):
    months: List[CalendarMonthSchema]


# ============ Helpers ============


def _fetch_session(session_id):
    return Session.objects.filter(id=session_id).prefetch_related("exercises").first()


def _parse_month(value: str):
    """Parse "YYYY-MM" into (year, month), or None if malformed."""
    try:
        year, month = (int(part) for part in value.split("-"))
    except ValueError:
        return None
    if not 1 <= month <= 12:
        return None
    return year, month


def _calendar_month(user, year: int, month: int):
    """Training dates in a month (planned sessions excluded), most recent session per date."""
    sessions = (
        Session.objects.filter(user=user, date__year=year, date__month=month)
        .exclude(status=Session.STATUS_PLANNED)
        .values("date")
        .annotate(session_id=models.Max("id"))
        .order_by("date")
    )
    return {
        "year": year,
        "month": month,
        "sessions": [{"date": s["date"], "session_id": s["session_id"]} for s in sessions],
    }


def _title_suggestions(queryset, limit: Optional[int] = None):
    """Group a queryset of exercises or sessions by title with use count and first and last dates, newest first."""
    date_field = "session__date" if queryset.model is Exercise else "date"
    rows = (
        queryset.values("title")
        .annotate(
            count=models.Count("id"),
            first_date=models.Min(date_field),
            last_date=models.Max(date_field),
        )
        .order_by("-last_date", "title")[:limit]
    )
    return list(rows)


def _validate_date(date: DateType, status: str):
    if status != Session.STATUS_PLANNED and date > dt.date.today():
        return "Date cannot be in the future"
    return None


# ============ Session Endpoints ============


@router.get("/sessions/", response={200: PaginatedSessionsSchema, 400: MessageSchema}, auth=django_auth)
def list_sessions(
    request,
    offset: int = 0,
    limit: int = 10,
    status: str = Session.STATUS_DONE,
    month: Optional[str] = None,
    q: str = "",
):
    """List sessions for the authenticated user with pagination.

    Filters by status (default "done"), optionally by month ("YYYY-MM"), and
    optionally by q, matched against the session title or any exercise title.
    """
    queryset = Session.objects.filter(user=request.user, status=status).prefetch_related(
        "exercises"
    )
    if q.strip():
        matching = Session.objects.filter(
            models.Q(title__icontains=q.strip()) | models.Q(exercises__title__icontains=q.strip())
        ).values("id")
        queryset = queryset.filter(id__in=matching)
    if month:
        parsed = _parse_month(month)
        if not parsed:
            return 400, {"message": "month must be YYYY-MM"}
        queryset = queryset.filter(date__year=parsed[0], date__month=parsed[1])
    total = queryset.count()
    sessions = queryset[offset : offset + limit]
    has_more = offset + limit < total
    return 200, {
        "items": sessions,
        "total": total,
        "has_more": has_more,
    }


@router.get("/sessions/open/", response=List[SessionSchema], auth=django_auth)
def list_open_sessions(request):
    """Planned and active sessions: active first, then planned by date."""
    sessions = (
        Session.objects.filter(
            user=request.user,
            status__in=[Session.STATUS_ACTIVE, Session.STATUS_PLANNED],
        )
        .prefetch_related("exercises")
        .order_by("status", "date", "id")  # "active" sorts before "planned"
    )
    return list(sessions)


@router.get("/sessions/autocomplete/", response=TitleSuggestionsSchema, auth=django_auth)
def session_title_autocomplete(request, q: str = ""):
    """Distinct session titles matching q, with use counts, most recent first."""
    if not q.strip():
        return {"suggestions": []}
    queryset = Session.objects.filter(user=request.user, title__icontains=q.strip())
    return {"suggestions": _title_suggestions(queryset, 8)}


@router.get("/sessions/calendar/", response=CalendarMonthSchema, auth=django_auth)
def get_calendar_month(request, year: int, month: int):
    """Get session dates for a given month. Returns most recent session per date."""
    return _calendar_month(request.user, year, month)


@router.get(
    "/sessions/calendar/year/",
    response={200: CalendarYearSchema, 400: MessageSchema},
    auth=django_auth,
)
def get_calendar_year(request, end: Optional[str] = None):
    """Training dates for the 12 months ending with `end` ("YYYY-MM", default this month)."""
    if end:
        parsed = _parse_month(end)
        if not parsed:
            return 400, {"message": "end must be YYYY-MM"}
        year, month = parsed
    else:
        today = dt.date.today()
        year, month = today.year, today.month

    months = []
    for _ in range(12):
        months.append(_calendar_month(request.user, year, month))
        year, month = (year - 1, 12) if month == 1 else (year, month - 1)
    months.reverse()
    return 200, {"months": months}


@router.post(
    "/sessions/", response={201: SessionSchema, 400: MessageSchema}, auth=django_auth
)
def create_session(request, data: SessionCreateSchema):
    """Create a new lifting session."""
    session = Session.objects.create(user=request.user, **data.dict())
    return 201, session


@router.post(
    "/sessions/with-exercises/",
    response={201: SessionSchema, 400: MessageSchema, 404: MessageSchema},
    auth=django_auth,
)
def create_session_with_exercises(request, data: SessionWithExercisesCreateSchema):
    """Create a new lifting session with exercises in a single atomic operation.

    status may be "planned" (a future date is allowed), "active" (starts it now)
    or "done". template_id records the template the session was started from.
    """
    valid_statuses = [choice[0] for choice in Session.STATUS_CHOICES]
    if data.status not in valid_statuses:
        return 400, {
            "message": f"Invalid status. Must be one of: {', '.join(valid_statuses)}"
        }

    date_error = _validate_date(data.date, data.status)
    if date_error:
        return 400, {"message": date_error}

    # Validate at least one exercise
    if not data.exercises:
        return 400, {"message": "At least one exercise is required"}

    template = None
    if data.template_id is not None:
        template = Template.objects.filter(id=data.template_id, user=request.user).first()
        if not template:
            return 404, {"message": "Template not found"}

    # Use transaction to ensure atomicity
    with transaction.atomic():
        session = Session.objects.create(
            user=request.user,
            title=data.title,
            date=data.date,
            comments=data.comments,
            status=data.status,
            started_at=timezone.now() if data.status == Session.STATUS_ACTIVE else None,
            template=template,
        )

        for i, exercise_data in enumerate(data.exercises):
            exercise_dict = exercise_data.dict()
            exercise_dict["position"] = i
            Exercise.objects.create(session=session, **exercise_dict)

    return 201, _fetch_session(session.id)


@router.put(
    "/sessions/{session_id}/with-exercises/",
    response={200: SessionSchema, 400: MessageSchema, 404: MessageSchema},
    auth=django_auth,
)
def update_session_with_exercises(request, session_id: int, data: SessionWithExercisesUpdateSchema):
    """Save a whole session from the editor in one atomic operation.

    Exercises with an id are updated, those without are created, and any of the
    session's exercises missing from the payload are deleted. Order follows the
    payload.
    """
    session = Session.objects.filter(id=session_id, user=request.user).first()
    if not session:
        return 404, {"message": "Session not found"}

    date_error = _validate_date(data.date, session.status)
    if date_error:
        return 400, {"message": date_error}

    if not data.exercises:
        return 400, {"message": "At least one exercise is required"}

    existing = {e.id: e for e in session.exercises.all()}
    with transaction.atomic():
        session.title = data.title
        session.date = data.date
        session.comments = data.comments
        session.save()

        kept = set()
        for i, exercise_data in enumerate(data.exercises):
            exercise_dict = exercise_data.dict()
            exercise_id = exercise_dict.pop("id")
            exercise_dict["position"] = i
            exercise = existing.get(exercise_id)
            if exercise:
                for field, value in exercise_dict.items():
                    setattr(exercise, field, value)
                exercise.save()
                kept.add(exercise.id)
            else:
                Exercise.objects.create(session=session, **exercise_dict)

        Exercise.objects.filter(id__in=set(existing) - kept).delete()

    return 200, _fetch_session(session.id)


@router.get(
    "/sessions/{session_id}/",
    response={200: SessionSchema, 404: MessageSchema},
    auth=django_auth,
)
def get_session(request, session_id: int):
    """Get a specific session by ID."""
    session = (
        Session.objects.filter(id=session_id, user=request.user)
        .prefetch_related("exercises")
        .first()
    )
    if not session:
        return 404, {"message": "Session not found"}
    return 200, session


@router.put(
    "/sessions/{session_id}/",
    response={200: SessionSchema, 404: MessageSchema},
    auth=django_auth,
)
def update_session(request, session_id: int, data: SessionUpdateSchema):
    """Update a session."""
    session = Session.objects.filter(id=session_id, user=request.user).first()
    if not session:
        return 404, {"message": "Session not found"}

    for field, value in data.dict(exclude_unset=True).items():
        setattr(session, field, value)
    session.save()

    return 200, _fetch_session(session_id)


@router.post(
    "/sessions/{session_id}/start/",
    response={200: SessionSchema, 400: MessageSchema, 404: MessageSchema},
    auth=django_auth,
)
def start_session(request, session_id: int, data: SessionStartSchema):
    """Start a planned session: it becomes active and is dated today."""
    session = Session.objects.filter(id=session_id, user=request.user).first()
    if not session:
        return 404, {"message": "Session not found"}
    if session.status != Session.STATUS_PLANNED:
        return 400, {"message": "Only a planned session can be started"}

    session.status = Session.STATUS_ACTIVE
    session.started_at = timezone.now()
    session.date = data.date or dt.date.today()
    session.save()
    return 200, _fetch_session(session_id)


@router.post(
    "/sessions/{session_id}/finish/",
    response={200: SessionSchema, 400: MessageSchema, 404: MessageSchema},
    auth=django_auth,
)
def finish_session(request, session_id: int, data: SessionFinishSchema):
    """Finish an active session.

    Sets never marked done are dropped, exercises left with no sets are
    deleted, and superset groups left with one member are dissolved.
    """
    session = Session.objects.filter(id=session_id, user=request.user).first()
    if not session:
        return 404, {"message": "Session not found"}
    if session.status != Session.STATUS_ACTIVE:
        return 400, {"message": "Only an active session can be finished"}

    with transaction.atomic():
        remaining = []
        for exercise in session.exercises.all():
            done_sets = [s for s in exercise.sets if s.get("done")]
            if done_sets:
                exercise.sets = done_sets
                remaining.append(exercise)
            else:
                exercise.delete()

        group_sizes = Counter(e.superset_group for e in remaining if e.superset_group is not None)
        for i, exercise in enumerate(remaining):
            exercise.position = i
            if exercise.superset_group is not None and group_sizes[exercise.superset_group] < 2:
                exercise.superset_group = None
            exercise.save()

        if data.comments is not None:
            session.comments = data.comments
        session.status = Session.STATUS_DONE
        session.finished_at = timezone.now()
        session.save()

    return 200, _fetch_session(session_id)


@router.delete(
    "/sessions/{session_id}/",
    response={200: MessageSchema, 404: MessageSchema},
    auth=django_auth,
)
def delete_session(request, session_id: int):
    """Delete a session and all its exercises."""
    session = Session.objects.filter(id=session_id, user=request.user).first()
    if not session:
        return 404, {"message": "Session not found"}
    session.delete()
    return 200, {"message": "Session deleted"}


# ============ Exercise Endpoints ============


@router.post(
    "/sessions/{session_id}/exercises/",
    response={201: ExerciseSchema, 404: MessageSchema},
    auth=django_auth,
)
def create_exercise(request, session_id: int, data: ExerciseCreateSchema):
    """Create an exercise within a session."""
    session = Session.objects.filter(id=session_id, user=request.user).first()
    if not session:
        return 404, {"message": "Session not found"}

    exercise_dict = data.dict()
    with transaction.atomic():
        if exercise_dict.get("position") is None:
            # Append to the end
            max_position = Exercise.objects.filter(session=session).aggregate(
                max_pos=models.Max("position")
            )["max_pos"]
            exercise_dict["position"] = 0 if max_position is None else max_position + 1
        else:
            # Insert, shifting later exercises down
            Exercise.objects.filter(
                session=session, position__gte=exercise_dict["position"]
            ).update(position=models.F("position") + 1)

        exercise = Exercise.objects.create(session=session, **exercise_dict)
    return 201, exercise


@router.get("/exercises/autocomplete/", response=TitleSuggestionsSchema, auth=django_auth)
def exercise_title_autocomplete(request, q: str = "", limit: int = 8):
    """Distinct exercise titles from the user's history with use counts, most recent first.

    An empty query returns the most recently used titles.
    """
    queryset = Exercise.objects.filter(
        session__user=request.user, session__status=Session.STATUS_DONE
    )
    if q.strip():
        queryset = queryset.filter(title__icontains=q.strip())
    return {"suggestions": _title_suggestions(queryset, limit)}


@router.get("/exercises/history/", response=ExerciseHistorySchema, auth=django_auth)
def exercise_history(
    request,
    title: str,
    limit: int = 3,
    offset: int = 0,
    exclude_session: Optional[int] = None,
):
    """Done outings of an exercise (exact title match) in finished sessions, newest first."""
    return services.exercise_history(request.user, title, limit, offset, exclude_session)


@router.put(
    "/exercises/{exercise_id}/",
    response={200: ExerciseSchema, 404: MessageSchema},
    auth=django_auth,
)
def update_exercise(request, exercise_id: int, data: ExerciseUpdateSchema):
    """Update an exercise."""
    exercise = Exercise.objects.filter(
        id=exercise_id, session__user=request.user
    ).first()
    if not exercise:
        return 404, {"message": "Exercise not found"}

    for field, value in data.dict(exclude_unset=True).items():
        setattr(exercise, field, value)
    exercise.save()
    return 200, exercise


@router.delete(
    "/exercises/{exercise_id}/",
    response={200: MessageSchema, 404: MessageSchema},
    auth=django_auth,
)
def delete_exercise(request, exercise_id: int):
    """Delete an exercise."""
    exercise = Exercise.objects.filter(
        id=exercise_id, session__user=request.user
    ).first()
    if not exercise:
        return 404, {"message": "Exercise not found"}
    exercise.delete()
    return 200, {"message": "Exercise deleted"}


# ============ Template Endpoints ============


@router.get("/templates/", response=List[TemplateSchema], auth=django_auth)
def list_templates(request):
    """Templates that aren't archived, newest edit first."""
    return list(
        Template.objects.filter(user=request.user, archived_at__isnull=True).prefetch_related(
            "exercises"
        )
    )


@router.get(
    "/templates/{template_id}/",
    response={200: TemplateSchema, 404: MessageSchema},
    auth=django_auth,
)
def get_template(request, template_id: int):
    """One template. Archived templates are still readable, so old links keep working."""
    template = (
        Template.objects.filter(id=template_id, user=request.user)
        .prefetch_related("exercises")
        .first()
    )
    if not template:
        return 404, {"message": "Template not found"}
    return 200, template


# ============ Search Endpoints ============


@router.get("/search/", response=SearchResponseSchema, auth=django_auth)
def search(request, q: str = ""):
    """Finished sessions and exercises whose titles match q.

    last_session is the most recent matching session, for "when did I last…"
    answers.
    """
    q = q.strip()
    if not q:
        return {"sessions": [], "exercises": [], "last_session": None}

    sessions = [
        {
            "id": s.id,
            "title": s.title,
            "date": s.date,
            "exercises": [{"title": e.title} for e in s.exercises.all()],
        }
        for s in Session.objects.filter(
            user=request.user, status=Session.STATUS_DONE, title__icontains=q
        ).prefetch_related("exercises")[:20]
    ]
    exercises = _title_suggestions(
        Exercise.objects.filter(
            session__user=request.user,
            session__status=Session.STATUS_DONE,
            title__icontains=q,
        ),
        20,
    )
    return {
        "sessions": sessions,
        "exercises": exercises,
        "last_session": sessions[0] if sessions else None,
    }


# ============ Search Endpoints ============
