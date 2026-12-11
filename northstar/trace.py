"""Job 5½ · Trace. Every step of every ticket, written two ways:

1. traces/<ticket>.json - always on, full detail, the audit record QA can open.
2. Langfuse (if LANGFUSE_* keys are set) - same spans, with personal data masked
   before it leaves the machine (emails, street addresses, people's names).

Span names follow the OpenTelemetry GenAI conventions used in Session 4:
  invoke_agent <name> (root) · chat <model> (model call) · execute_tool <tool> (tool call)
plus our own steps (lookup, glossary, rules, reply_check). Versions of prompt, model,
rules, ontology, glossary and data are stamped on every root span.
"""
import json
import os
import re
import time
import uuid
from contextlib import contextmanager, nullcontext

from .config import TRACE_DIR, VERSIONS

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_ADDR = re.compile(r"\b\d{1,5}[/\d]*\s+[A-Z][\w.' ]+?(?:Ave|St|Street|Rd|Road|Pl|Platz|Dr|Way|Str|Landstr|Instronics)\b[^\"\n]{0,40}")
_NAMES = re.compile(r"\b(Dr\.\s+)?(Samuel Pierce|Kavitha Natarajan|Astrid Holm|Marcus Reynolds)\b")


def mask(obj):
    """Presidio-style masking for data leaving the machine. Known field types, regex-detected."""
    if isinstance(obj, str):
        s = _EMAIL.sub("<EMAIL>", obj)
        s = _ADDR.sub("<ADDRESS>", s)
        return _NAMES.sub("<PERSON>", s)
    if isinstance(obj, dict):
        return {k: ("<ADDRESS>" if "address" in k.lower() and isinstance(v, str) else mask(v)) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [mask(x) for x in obj]
    return obj


def _langfuse():
    if not (os.getenv("LANGFUSE_PUBLIC_KEY") and os.getenv("LANGFUSE_SECRET_KEY")):
        return None
    try:
        from langfuse import get_client
        return get_client()
    except Exception:
        return None


class Tracer:
    def __init__(self, ticket_id, user="ops-desk"):
        self.ticket_id = ticket_id
        self.trace_id = uuid.uuid4().hex[:16]
        self.spans = []
        self._stack = []
        self.lf = _langfuse()
        self.user = user
        self.url = None

    @contextmanager
    def span(self, name, kind="span", input=None, **attrs):
        sid = uuid.uuid4().hex[:8]
        rec = {"span_id": sid, "parent": self._stack[-1] if self._stack else None, "name": name, "kind": kind,
               "start": time.time(), "input": input, "attrs": attrs}
        self.spans.append(rec)
        self._stack.append(sid)
        lf_type = {"generation": "generation", "tool": "tool", "guardrail": "guardrail", "agent": "agent",
                   "retriever": "retriever"}.get(kind, "span")
        cm = (self.lf.start_as_current_observation(name=name, as_type=lf_type, input=mask(input),
                                                   metadata=mask(attrs))
              if self.lf else nullcontext())
        try:
            with cm as obs:
                handle = _Handle(rec, obs)
                yield handle
                if obs is not None:
                    upd = {"output": mask(rec.get("output")), "metadata": mask(rec["attrs"])}
                    if kind == "generation" and rec["attrs"].get("model"):
                        upd.update(model=rec["attrs"]["model"],
                                   usage_details={"input": rec["attrs"].get("input_tokens", 0),
                                                  "output": rec["attrs"].get("output_tokens", 0)},
                                   cost_details={"total": rec["attrs"].get("cost_usd", 0.0)})
                    if rec["attrs"].get("level"):
                        upd["level"] = rec["attrs"]["level"]
                    obs.update(**upd)
                    if not self._stack[:-1] and self.lf:
                        try:
                            self.url = self.lf.get_trace_url()
                        except Exception:
                            pass
        finally:
            rec["end"] = time.time()
            rec["ms"] = round((rec["end"] - rec["start"]) * 1000, 1)
            self._stack.pop()

    def root(self, **attrs):
        """Root span with trace-level labels propagated to every child (user, session, versions)."""
        if self.lf:
            from langfuse import propagate_attributes
            prop = propagate_attributes(user_id=self.user, session_id=self.ticket_id, trace_name=f"ticket {self.ticket_id}",
                                        version=VERSIONS["rules"], tags=[VERSIONS["prompt"], VERSIONS["model"]],
                                        metadata={k: str(v) for k, v in VERSIONS.items()})
        else:
            prop = nullcontext()
        return _Root(self, prop, attrs)

    def save(self, result):
        TRACE_DIR.mkdir(exist_ok=True)
        doc = {"trace_id": self.trace_id, "ticket_id": self.ticket_id, "versions": VERSIONS,
               "langfuse_url": self.url, "spans": self.spans, "result": result}
        path = TRACE_DIR / f"{self.ticket_id}.json"
        path.write_text(json.dumps(doc, indent=1, default=str))
        if self.lf:
            self.lf.flush()
        return path


class _Root:
    def __init__(self, tracer, prop, attrs):
        self.t, self.prop, self.attrs = tracer, prop, attrs

    def __enter__(self):
        self.prop.__enter__()
        self.cm = self.t.span("invoke_agent northstar-ops-desk", kind="agent", input=self.attrs.get("input"),
                              ticket_id=self.t.ticket_id, **VERSIONS)
        return self.cm.__enter__()

    def __exit__(self, *exc):
        r = self.cm.__exit__(*exc)
        self.prop.__exit__(*exc)
        return r


class _Handle:
    def __init__(self, rec, obs):
        self.rec, self.obs = rec, obs

    def end(self, output=None, **attrs):
        self.rec["output"] = output
        self.rec["attrs"].update(attrs)
