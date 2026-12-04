from app.notifications.outbox import Reminder
from app.notifications.service import NotificationResult, NotificationService, NotificationWorker

notification_service = NotificationService()
notification_worker = NotificationWorker(notification_service)

__all__ = ["NotificationResult", "NotificationService", "NotificationWorker", "Reminder", "notification_service", "notification_worker"]
