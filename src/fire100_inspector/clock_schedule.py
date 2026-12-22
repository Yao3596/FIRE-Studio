"""USB clock deadlines. Only a fresh, idle device scan may consume a deadline."""


class ClockSchedule:
    INTERVAL = 3600
    COOLDOWN = 30

    def __init__(self):
        self.path = None
        self.deadline = 0
        self.last_attempt = None
        self.last_path = None

    def changed(self):
        """Queue an update for the next scan, including after a Windows resume."""
        self.deadline = 0

    def due(self, path, now):
        if self.path != path:
            self.path = path
            self.changed()
        if not path or now < self.deadline:
            return False
        return (
            path != self.last_path
            or self.last_attempt is None
            or now - self.last_attempt >= self.COOLDOWN
        )

    def started(self, path, now):
        # Count manual syncs and failures too. Errors prompt an immediate rescan.
        self.path = self.last_path = path
        self.last_attempt = now
        self.deadline = now + self.INTERVAL
