"""Beijing-time polling windows, shared by one MoviePilot scheduler job."""

from apscheduler.triggers.combining import OrTrigger
from apscheduler.triggers.cron import CronTrigger

from .core import BEIJING_TZ


SCHEDULE_SUMMARY = "周一至周五 08:00–16:00 每分钟，其余时间每半小时；周六、周日每小时"


def build_check_trigger():
    return OrTrigger([
        CronTrigger(
            day_of_week="mon-fri", hour="8-15", minute="*", second=0,
            timezone=BEIJING_TZ,
        ),
        CronTrigger(
            day_of_week="mon-fri", hour="0-7,16-23", minute="0,30", second=0,
            timezone=BEIJING_TZ,
        ),
        CronTrigger(
            day_of_week="sat,sun", minute=0, second=0, timezone=BEIJING_TZ,
        ),
    ])
