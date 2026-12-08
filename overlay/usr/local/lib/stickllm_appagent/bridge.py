"""Job queue between the service and the ONLYOFFICE editor plugin. The plugin long-polls /oo/poll, runs the
JS body with Asc.plugin.callCommand inside the open editor (Presentation API), and posts the JSON result to /oo/result.

v0.8.20: bind poll sessions to a document key so two open editors do not steal each other's jobs.
"""
import itertools, json, queue, threading, time

class Bridge:
    def __init__(self):
        self.jobs = queue.Queue()
        self.res = {}
        self.cv = threading.Condition()
        self.ids = itertools.count(1)
        self.last_poll = 0.0
        self.client = None
        # doc_key -> {client, last_poll}; at most one active editor per key
        self.sessions = {}
        self._lock = threading.Lock()

    def connected(self, within=30):
        return time.time() - self.last_poll < within

    def active_clients(self, within=30):
        now = time.time()
        with self._lock:
            return {
                k: v for k, v in self.sessions.items()
                if now - float(v.get("last_poll") or 0) < within
            }

    def run(self, body, timeout=30, doc_key=None):
        """body = JS statements; P = presentation, S = the shown slide; must `return` a JSON-able value. Returns the value or raises."""
        active = self.active_clients()
        if len(active) > 1 and doc_key is None:
            raise RuntimeError(
                "editor: more than one ONLYOFFICE editor is connected; "
                "close the extra decks or pass a document key"
            )
        if doc_key and doc_key not in active and active:
            # Prefer the matching session; if missing, refuse rather than cross-talk.
            raise RuntimeError(
                "editor: no connected editor for document key %r (connected: %s)"
                % (doc_key, ", ".join(sorted(active)) or "none")
            )
        jid = next(self.ids)
        code = ("try { var P = Api.GetPresentation(); var __ci = (P.GetCurSlideIndex ? P.GetCurSlideIndex() : 0); var S = P.GetSlideByIndex(__ci >= 0 ? __ci : 0) || P.GetSlideByIndex(0);\n%s\n} catch (e) {"
                " return JSON.stringify({__error: String(e && e.message || e)}); }") % body
        wrapped = "var __r = (function(){ %s })(); return typeof __r === 'string' ? __r : JSON.stringify(__r);" % code
        self.jobs.put({"id": jid, "code": wrapped, "doc_key": doc_key})
        end = time.time() + timeout
        with self.cv:
            while jid not in self.res:
                left = end - time.time()
                if left <= 0: raise TimeoutError("editor plugin did not answer in %ds (is the editor open?)" % timeout)
                self.cv.wait(left)
            r = self.res.pop(jid)
        if isinstance(r, str):
            try: r = json.loads(r)
            except Exception: pass
        if isinstance(r, dict) and "__error" in r: raise RuntimeError("editor: " + r["__error"])
        return r

    def poll(self, client, wait=20, doc_key=None):
        key = (doc_key or "").strip() or (client or "").strip() or "default"
        with self._lock:
            # Reject a second distinct client for the same key while another is fresh.
            cur = self.sessions.get(key)
            now = time.time()
            if cur and cur.get("client") and client and cur["client"] != client and now - float(cur.get("last_poll") or 0) < 30:
                return {"error": "session_busy", "message": "another editor is already connected for this document"}
            self.sessions[key] = {"client": client, "last_poll": now, "doc_key": key}
            self.client = client
            self.last_poll = now
        try:
            while True:
                j = self.jobs.get(timeout=wait)
                job_key = (j.get("doc_key") or "").strip()
                if job_key and job_key != key:
                    # Not for this editor — put back and keep waiting briefly.
                    self.jobs.put(j)
                    time.sleep(0.05)
                    continue
                return j
        except queue.Empty:
            return None
        finally:
            with self._lock:
                if key in self.sessions:
                    self.sessions[key]["last_poll"] = time.time()
            self.last_poll = time.time()

    def result(self, jid, value):
        with self.cv: self.res[int(jid)] = value; self.cv.notify_all()
