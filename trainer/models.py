import uuid

from django.db import models
from django.db.models import Q
from django.utils import timezone

from . import policy


class Family(models.Model):
    """An independent tenant with one parent key and any number of devices."""

    key_digest = models.CharField(max_length=64, unique=True, null=True)

    password = models.CharField(max_length=255)
    created = models.DateTimeField(default=timezone.now)

    @property
    def can_invite(self):
        # The installation owner can issue invitations but has no access to other tenants.
        return self.pk == 1


class FamilyInvite(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    issuer = models.ForeignKey(Family, on_delete=models.PROTECT, related_name="pending_invitations")
    destination = models.OneToOneField(
        Family, on_delete=models.CASCADE, related_name="pending_activation"
    )
    digest = models.CharField(max_length=64, unique=True)
    note = models.CharField(max_length=70, blank=True)
    created = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=~Q(issuer=models.F("destination")), name="distinct_invitation_destination"
            )
        ]


class Child(models.Model):
    adult = models.BooleanField(default=False)

    @property
    def directions(self):
        return ("en_ru", "ru_en") if self.adult else ("written",)

    @property
    def started_field(self):
        return "adult_started" if self.adult else "introduced"

    @property
    def learned_field(self):
        return "adult_learned" if self.adult else "learned"

    family = models.ForeignKey(Family, on_delete=models.PROTECT)
    name = models.CharField(max_length=50)
    daily = models.PositiveSmallIntegerField(default=policy.NEW_PER_DAY)
    lesson_size = models.PositiveSmallIntegerField(default=policy.LESSON_SIZE)
    reminder = models.CharField(max_length=5, default=policy.DEFAULT_REMINDER, blank=True)
    active = models.BooleanField(default=True)
    created = models.DateTimeField(default=timezone.now)


class AccessCode(models.Model):
    nonce = models.UUIDField(null=True)
    digest = models.CharField(max_length=64, unique=True)
    child = models.OneToOneField(Child, on_delete=models.CASCADE)


class FailedLogin(models.Model):
    fingerprint = models.CharField(max_length=64)
    at = models.DateTimeField(default=timezone.now, db_index=True)


class Device(models.Model):
    digest = models.CharField(max_length=64, unique=True)
    family = models.ForeignKey(Family, on_delete=models.CASCADE)
    child = models.ForeignKey(Child, null=True, on_delete=models.CASCADE)
    label = models.CharField(max_length=70)
    created = models.DateTimeField(default=timezone.now)
    seen = models.DateTimeField(default=timezone.now)
    expires = models.DateTimeField()
    revoked = models.BooleanField(default=False)

    @property
    def role(self):
        return "child" if self.child_id else "parent"


class AgentKey(models.Model):
    digest = models.CharField(max_length=64, unique=True)
    family = models.ForeignKey(Family, on_delete=models.CASCADE)
    children = models.ManyToManyField(Child)
    name = models.CharField(max_length=50)
    read = models.BooleanField()
    write = models.BooleanField()
    revoked = models.BooleanField(default=False)
    created = models.DateTimeField(default=timezone.now)
    role = "hermes"


class Receipt(models.Model):
    principal = models.CharField(max_length=64)
    route = models.CharField(max_length=100)
    key = models.CharField(max_length=128)
    checksum = models.CharField(max_length=64)
    result = models.JSONField()
    created = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["principal", "route", "key"], name="once_per_operation")
        ]


class Entry(models.Model):
    # scope=0 is approved only within this family. Other entries belong to one child.
    family = models.ForeignKey(Family, on_delete=models.PROTECT)
    scope = models.PositiveBigIntegerField(default=0)
    fingerprint = models.CharField(max_length=64)
    data = models.JSONField()
    author = models.CharField(max_length=80)
    version = models.PositiveIntegerField(default=1)
    created = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["family", "scope", "fingerprint"], name="family_sense_per_scope"
            )
        ]


class Revision(models.Model):
    entry = models.ForeignKey(Entry, on_delete=models.PROTECT, related_name="revisions")
    data = models.JSONField()
    version = models.PositiveIntegerField()
    author = models.CharField(max_length=80)
    at = models.DateTimeField(default=timezone.now)


class Assignment(models.Model):
    adult_started = models.DateTimeField(null=True)
    adult_learned = models.DateTimeField(null=True)

    child = models.ForeignKey(Child, on_delete=models.PROTECT, related_name="assignments")
    entry = models.ForeignKey(Entry, on_delete=models.PROTECT, related_name="assignments")
    sets = models.JSONField(default=list)
    source = models.CharField(max_length=12)
    required = models.BooleanField()
    active = models.BooleanField(default=True)
    created = models.DateTimeField(default=timezone.now)
    introduced = models.DateTimeField(null=True)
    learned = models.DateTimeField(null=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["child", "entry"], name="one_assignment")]
        indexes = [models.Index(fields=["child", "active", "introduced"])]


class TodayGoal(models.Model):
    """At most one current selection per assignment and learning mode."""

    assignment = models.ForeignKey(Assignment, on_delete=models.CASCADE)
    adult = models.BooleanField()
    day = models.DateField()
    version = models.PositiveIntegerField()
    streaks = models.JSONField(default=dict)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["assignment", "adult"], name="one_daily_word_goal")
        ]


class Inbox(models.Model):
    child = models.ForeignKey(Child, on_delete=models.PROTECT, related_name="inbox")
    kind = models.CharField(max_length=16)
    data = models.JSONField()
    assignment = models.ForeignKey(Assignment, on_delete=models.PROTECT, null=True)
    resolved = models.DateTimeField(null=True)
    created = models.DateTimeField(default=timezone.now)

    class Meta:
        indexes = [models.Index(fields=["child", "resolved", "kind"])]


class Card(models.Model):
    direction = models.CharField(max_length=8, default="written")

    assignment = models.ForeignKey(Assignment, on_delete=models.PROTECT, related_name="cards")
    child = models.ForeignKey(Child, on_delete=models.PROTECT)
    form = models.CharField(max_length=4)
    score = models.PositiveSmallIntegerField(default=0)
    best = models.PositiveSmallIntegerField(default=0)
    milestones = models.JSONField(default=dict)
    state = models.JSONField(default=dict)
    due = models.DateTimeField(null=True)
    exposure = models.DateTimeField(null=True)
    last = models.DateTimeField(null=True)
    failed = models.BooleanField(default=False)
    generation = models.PositiveIntegerField(default=1)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["assignment", "form", "direction"], name="one_form_direction"
            ),
            models.CheckConstraint(
                condition=Q(direction__in=["written", "en_ru", "ru_en"]), name="valid_direction"
            ),
            models.CheckConstraint(condition=Q(score__lte=4, best__lte=4), name="valid_score"),
        ]
        indexes = [models.Index(fields=["child", "due"])]


class Lesson(models.Model):
    # Only the server selects the card IDs, directions, order, versions and limits.
    packet = models.JSONField(default=dict, db_default={})
    child = models.ForeignKey(Child, on_delete=models.PROTECT)
    started = models.DateTimeField(default=timezone.now)
    finished = models.DateTimeField(null=True)
    target = models.PositiveSmallIntegerField()
    preview = models.ForeignKey(Assignment, null=True, on_delete=models.PROTECT)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["child"], condition=Q(finished__isnull=True), name="one_lesson"
            )
        ]


class Question(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    child = models.ForeignKey(Child, on_delete=models.PROTECT)
    card = models.ForeignKey(Card, on_delete=models.PROTECT)
    lesson = models.ForeignKey(Lesson, on_delete=models.PROTECT, related_name="questions")
    version = models.PositiveIntegerField()
    snapshot = models.JSONField()
    issued = models.DateTimeField(default=timezone.now)
    status = models.CharField(max_length=12, default="open")
    offline = models.BooleanField(default=False)
    decision = models.CharField(max_length=12, blank=True, default="")
    revealed_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["child"], condition=Q(status="open"), name="one_open_question"
            )
        ]


class Attempt(models.Model):
    question = models.OneToOneField(Question, on_delete=models.PROTECT, related_name="attempt")
    child = models.ForeignKey(Child, on_delete=models.PROTECT)
    assignment = models.ForeignKey(Assignment, on_delete=models.PROTECT, related_name="attempts")
    form = models.CharField(max_length=4)
    at = models.DateTimeField(default=timezone.now)
    action = models.CharField(max_length=16)
    answer = models.TextField(blank=True)
    result = models.CharField(max_length=16)
    before = models.PositiveSmallIntegerField()
    after = models.PositiveSmallIntegerField()
    review = models.JSONField()
    feedback = models.JSONField()
    seconds = models.PositiveSmallIntegerField(default=0)

    class Meta:
        indexes = [models.Index(fields=["child", "at"]), models.Index(fields=["assignment", "at"])]


class OralCheck(models.Model):
    child = models.ForeignKey(Child, on_delete=models.PROTECT)
    parent = models.ForeignKey(Device, on_delete=models.PROTECT)
    created = models.DateTimeField(default=timezone.now)
    finished = models.DateTimeField(null=True)
    items = models.JSONField()
    results = models.JSONField(null=True)


class ActivityWatch(models.Model):
    """Explicit scope assigned by a parent, independent of the learner's own reminder."""

    recipient = models.OneToOneField(Child, on_delete=models.CASCADE, related_name="activity_watch")
    learners = models.ManyToManyField(Child, related_name="activity_watchers")
    first_answer = models.BooleanField(default=True)
    missing_at = models.CharField(max_length=5, default=policy.DEFAULT_FAMILY_CHECK, blank=True)


class Subscription(models.Model):
    last_test = models.DateTimeField(null=True)
    device = models.ForeignKey(Device, on_delete=models.CASCADE)
    endpoint = models.URLField(max_length=2048, unique=True)
    keys = models.JSONField()


class Delivery(models.Model):
    PERSONAL = "personal"
    STUDIED = "studied"
    MISSING = "missing"
    kind = models.CharField(max_length=12, default=PERSONAL)
    learner = models.ForeignKey(Child, null=True, on_delete=models.CASCADE)
    device = models.ForeignKey(Device, on_delete=models.CASCADE)
    day = models.DateField()
    status = models.CharField(max_length=20, default="pending")

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["device", "day", "kind"], condition=Q(learner=None), name="daily_by_kind"
            ),
            models.UniqueConstraint(
                fields=["device", "day", "kind", "learner"],
                condition=Q(learner__isnull=False),
                name="daily_by_learner",
            ),
            models.CheckConstraint(
                condition=Q(kind="studied", learner__isnull=False)
                | Q(kind__in=["personal", "missing"], learner__isnull=True),
                name="valid_delivery_kind",
            ),
        ]
