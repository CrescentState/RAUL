"""A single session-owning thread; the UI only sends jobs and receives events."""

from queue import Empty, Queue
from threading import Event, Lock, Thread

from ..config import load_config
from ..runtime import open_session


class SessionWorker:
    def __init__(
        self, emit, *, config_path=None, session_factory=open_session, config_loader=load_config
    ):
        self.emit = emit
        self.config_path = config_path
        self.session_factory = session_factory
        self.config_loader = config_loader
        self.jobs = Queue()
        self.stop = Event()
        self.cancel = Event()
        self.lock = Lock()
        self.busy = True
        self.ready = False
        self.thread = Thread(target=self.run, name="raul-session", daemon=True)

    def start(self):
        self.thread.start()

    def submit(self, kind, value):
        with self.lock:
            if self.busy or not self.ready or self.stop.is_set():
                return False
            self.busy = True
            self.cancel = Event()
            self.jobs.put((kind, value, self.cancel))
            return True

    def request_stop(self):
        self.cancel.set()

    def close(self):
        self.stop.set()
        self.cancel.set()
        self.jobs.put(None)

    def password(self, prompt):
        response = Queue(maxsize=1)
        self.emit("password", (prompt, response))
        while not self.stop.is_set():
            try:
                return response.get(timeout=0.1)
            except Empty:
                continue
        return None

    def run(self):
        try:
            config = self.config_loader(self.config_path)
            with self.session_factory(
                config,
                password=self.password,
                notify=self.emit,
                on_text=lambda text: self.emit("text", text),
                on_tool=lambda tool: self.emit("tool", tool),
                on_activity=lambda state, detail: self.emit("activity", (state, detail)),
            ) as session:
                self.ready = True
                self.busy = False
                self.emit("ready", None)
                while not self.stop.is_set():
                    job = self.jobs.get()
                    if job is None:
                        break
                    kind, value, cancelled = job
                    try:
                        if kind == "inspect":
                            result = session.inspect(value)
                            self.emit("inspection", (value, result))
                        elif kind == "choice":
                            result = session.agent.respond_choice(*value, cancel_event=cancelled)
                            self.emit("result", result)
                        else:
                            result = session.command(value, cancel_event=cancelled)
                            self.emit("result", result)
                    except Exception as exc:
                        self.emit("error", str(exc))
                        if getattr(session.agent, "_archive_failed", False):
                            raise
                    finally:
                        with self.lock:
                            self.busy = False
                        self.emit("idle", None)
        except Exception as exc:
            if not self.stop.is_set():
                self.emit("fatal", str(exc))
        finally:
            self.ready = False
            self.emit("closed", None)
