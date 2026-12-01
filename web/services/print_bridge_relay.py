"""Short-lived, session-scoped handoff between a browser and its Print Bridge."""

import hashlib
import secrets
import threading
import time
from dataclasses import dataclass


PAIR_TTL = 300
SESSION_TTL = 8 * 60 * 60
ONLINE_TTL = 20
CLAIM_TTL = 25
JOB_TTL = 480
MAX_DEVICES = 512


class BridgeError(Exception):
    def __init__(self, status, code):
        self.status = status
        self.code = code


@dataclass
class Job:
    id: str
    expires: float
    payload: dict | None
    result: dict | None = None


@dataclass
class Connection:
    owner: str
    credential: str
    expires: float
    seen: float | None = None
    job: Job | None = None


def _digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


class PrintBridgeRelay:
    def __init__(self, now=time.monotonic):
        self.now = now
        self.lock = threading.Lock()
        self.owners = {}
        self.credentials = {}

    def _remove(self, device):
        del self.owners[device.owner]
        del self.credentials[device.credential]

    def _prune(self, now):
        for device in list(self.owners.values()):
            if now >= device.expires:
                self._remove(device)
            elif device.job and now >= device.job.expires:
                if device.job.result is None:
                    device.job.payload = None
                    device.job.result = {"ok": False, "error": "job-timeout"}

    def start(self, owner):
        code = secrets.token_urlsafe(15)
        digest = _digest(code)
        with self.lock:
            now = self.now()
            self._prune(now)
            if owner in self.owners:
                self._remove(self.owners[owner])
            if len(self.owners) >= MAX_DEVICES:
                raise BridgeError(503, "relay-busy")
            device = Connection(owner, digest, now + PAIR_TTL)
            self.owners[owner] = self.credentials[digest] = device
        return code

    def pair(self, code):
        token = secrets.token_urlsafe(32)
        with self.lock:
            now = self.now()
            self._prune(now)
            device = self.credentials.get(_digest(code))
            if not device or device.seen is not None:
                raise BridgeError(401, "code-invalid")
            del self.credentials[device.credential]
            device.credential = _digest(token)
            self.credentials[device.credential] = device
            device.seen = now
            device.expires = now + SESSION_TTL
        return token

    def disconnect(self, owner):
        with self.lock:
            self._prune(self.now())
            if owner in self.owners:
                self._remove(self.owners[owner])

    def status(self, owner):
        with self.lock:
            now = self.now()
            self._prune(now)
            device = self.owners.get(owner)
            if not device:
                return "unpaired"
            if device.seen is None:
                return "waiting"
            if device.job and device.job.result is None:
                return "busy"
            return "online" if now - device.seen < ONLINE_TTL else "offline"

    def submit(self, owner, payload):
        with self.lock:
            now = self.now()
            self._prune(now)
            device = self.owners.get(owner)
            if device and device.job and device.job.result is None:
                raise BridgeError(409, "busy")
            if not device or device.seen is None or now - device.seen >= ONLINE_TTL:
                raise BridgeError(409, "offline")
            job = Job(secrets.token_urlsafe(16), now + CLAIM_TTL, payload)
            device.job = job
            return job.id

    def result(self, owner, job_id):
        with self.lock:
            self._prune(self.now())
            device = self.owners.get(owner)
            if not device or not device.job or device.job.id != job_id:
                raise BridgeError(404, "job-missing")
            return device.job.result

    def _agent(self, token):
        now = self.now()
        self._prune(now)
        device = self.credentials.get(_digest(token))
        if not device or device.seen is None:
            raise BridgeError(401, "agent-expired")
        device.seen = now
        return device

    def poll(self, token):
        with self.lock:
            job = self._agent(token).job
            if job and job.payload is not None:
                payload, job.payload = job.payload, None
                job.expires = self.now() + JOB_TTL
                return {"id": job.id, **payload}
            return None

    def complete(self, token, job_id, result):
        with self.lock:
            job = self._agent(token).job
            if not job or job.id != job_id or job.payload is not None:
                raise BridgeError(404, "job-missing")
            if job.result is None:
                job.result = result
