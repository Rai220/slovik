"""One place for the family's defaults and learning policy."""

from datetime import timedelta

NEW_PER_DAY = 5
LESSON_SIZE = 10
MAX_DAILY = 100
MAX_LESSON = 50
CODE_LIFETIME = timedelta(minutes=10)
DEVICE_LIFETIME = timedelta(days=365)
MAX_ORAL = 10
MAX_BATCH = 300
MAX_PERSONAL = 30
MAX_ACTIVE_SECONDS = 60
STARTER_SIZE = 30
MAX_RESERVE = 20
RETENTION = 0.90
FSRS_PARAMETERS = (
    0.212,
    1.2931,
    2.3065,
    8.2956,
    6.4133,
    0.8334,
    3.0194,
    0.001,
    1.8722,
    0.1666,
    0.796,
    1.4835,
    0.0614,
    0.2629,
    1.6483,
    0.6014,
    1.8729,
    0.5425,
    0.0912,
    0.0658,
    0.1542,
)
STEPS = (timedelta(minutes=1), timedelta(minutes=10))
RELEARN = (timedelta(minutes=10),)
INTERVALS = tuple(timedelta(days=n) for n in (0, 1, 7, 30))
LABELS = ("Нужно повторить", "Учу", "Вспоминаю", "Выучено", "Помню через месяц")
LEARNED = 3
MASTERED = 4
FORMS = ("v1", "v2", "v3")
DEFAULT_REMINDER = "18:00"

DEFAULT_FAMILY_CHECK = "20:00"
