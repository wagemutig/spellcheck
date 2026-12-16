"""In-memory background jobs for checks with progress (never persisted)."""
import secrets
import threading
import time


class TooManyJobs(Exception):
    pass


class Job:
    def __init__(self, user):
        self.id = secrets.token_urlsafe(16)
        self.user = user
        self.created = time.time()
        self.t0 = time.monotonic()
        self.kind = "paste"
        self.words = None
        self.pages_total = None
        self.pages_done = 0
        self.ocr_elapsed = 0.0
        self.extract_done = False
        self.check_t0 = None        # monotonic time when LanguageTool/KI started
        self.lt_done = False
        self.ki = "pending"          # pending | done | skip | error
        self.render_done = False
        self.warm = True
        self.est_total = None
        self.error = None
        self.result = None           # (status, html)

    @property
    def finished(self):
        return self.result is not None or self.error is not None

    def finish(self, status, html):
        self.result = (status, html)

    def fail(self, message):
        self.error = message


class _NoJob(Job):
    """Progress sink for the synchronous /check route."""
    def __init__(self):
        super().__init__("")


class JobStore:
    def __init__(self, per_user=2, total=6, ttl=600):
        self.per_user, self.total, self.ttl = per_user, total, ttl
        self.jobs = {}
        self.lock = threading.Lock()

    def expire(self):
        cutoff = time.time() - self.ttl
        with self.lock:
            for k in [k for k, j in self.jobs.items() if j.created < cutoff]:
                del self.jobs[k]

    def create(self, user):
        self.expire()
        with self.lock:
            running = [j for j in self.jobs.values() if not j.finished]
            if len(running) >= self.total or sum(j.user == user for j in running) >= self.per_user:
                raise TooManyJobs()
            job = Job(user)
            self.jobs[job.id] = job
            return job

    def get(self, job_id, user):
        self.expire()
        j = self.jobs.get(job_id)
        return j if j is not None and j.user == user else None

    def take_result(self, job_id, user):
        with self.lock:
            j = self.jobs.get(job_id)
            if j is None or j.user != user or j.result is None:
                return None
            del self.jobs[job_id]
            return j.result
