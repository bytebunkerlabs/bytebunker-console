"""Zero-bloat tool & skill selection, compatible with a local decision model.

Local models lose speed and accuracy when 60-100 MCP tool JSON schemas are
dumped into every turn. This module keeps the default prompt lean:

  1. Core baseline tools stay loaded: the app's own servers (sandboxed Bash
     from mcp_terminal, and scheduling from mcp_jobs, so "remind me every
     morning" finds its tool whatever else is installed), tools pinned to
     the active Project or Chat, tools named in attached Skills' `tools:`
     frontmatter, and packs already used earlier in the chat.
  2. Unloaded MCP packs are ranked for the user's message by a DecisionRouter:
       - ModelDecisionRouter when `roles.decision` names a live local model
         (a tiny JSON classification prompt, <300 tokens, temp=0, fallback on
         any error or timeout);
       - HeuristicDecisionRouter otherwise (fast stdlib lexical/token scorer
         over server names, catalog descriptions, and tool names/summaries).
  3. Whenever any enabled MCP pack remains unloaded, a single lightweight
     meta-tool `bb__use_tools` (~90 tokens) lists those packs by name and
     summary so the main model can hot-load any pack mid-turn on hop N and
     call its tools on hop N+1.
"""
from __future__ import annotations

import fnmatch
import json
import re

META_TOOL_NAME = "bb__use_tools"
DEFAULT_SOFT_BUDGET = 12     # below or at this total tool count, send everything directly
DEFAULT_AUTO_CAP = 18        # soft cap on auto-selected tools before progressive loading

_WORD = re.compile(r"[a-z0-9][a-z0-9_-]{1,30}")
_STOP = {
    "the", "and", "for", "with", "that", "this", "from", "into", "your", "have",
    "what", "when", "where", "which", "will", "would", "could", "should", "about",
    "make", "made", "like", "just", "also", "some", "more", "than", "then", "them",
    "they", "their", "there", "here", "over", "under", "only", "each", "every",
    "tool", "tools", "server", "model", "run", "runs", "running", "use", "using",
    "call", "calls", "please", "help", "check", "show", "list", "read", "get",
}


def tokenize(text: str) -> set[str]:
    """Normalized content tokens plus prefix stems for fast intent matching."""
    if not text:
        return set()
    raw = {w for w in _WORD.findall(text.lower()) if w not in _STOP and len(w) >= 2}
    out = set(raw)
    for w in raw:
        for part in re.split(r"[_-]+", w):
            if len(part) >= 3 and part not in _STOP:
                out.add(part)
        if len(w) >= 5 and w.endswith("s"):
            out.add(w[:-1])
        if len(w) >= 6 and w.endswith("ing"):
            out.add(w[:-3])
    return out


def server_of(flat_name: str, sep: str = "__") -> str:
    return flat_name.split(sep, 1)[0] if sep in (flat_name or "") else ""


def match_skill_tools(patterns: list[str], all_tool_names: list[str], sep: str = "__") -> set[str]:
    """Resolve a SKILL.md `tools:` list against flattened `<server>__<tool>` names.
    Accepts exact `burp__send_http1_request`, wildcards `burp__*`, bare server
    names `burp`, or bare tool suffixes `send_http1_request`."""
    matched = set()
    for raw in patterns or []:
        pat = str(raw or "").strip()
        if not pat:
            continue
        for name in all_tool_names:
            srv, _, short = name.partition(sep)
            if pat == name or pat == srv or pat == short:
                matched.add(name)
            elif "*" in pat or "?" in pat:
                if fnmatch.fnmatchcase(name, pat) or fnmatch.fnmatchcase(short, pat):
                    matched.add(name)
    return matched


def summarize_packs(defs: list[dict], specs: dict | None = None,
                    catalog_lookup=None, sep: str = "__") -> dict[str, dict]:
    """Group OpenAI-shaped tool defs into per-server pack summaries."""
    packs: dict[str, dict] = {}
    specs = specs or {}
    for t in defs or []:
        fn = (t or {}).get("function") or {}
        flat = fn.get("name") or ""
        srv, _, short = flat.partition(sep)
        if not srv:
            continue
        p = packs.setdefault(srv, {"name": srv, "tools": [], "short_names": [], "descriptions": [], "summary": ""})
        p["tools"].append(t)
        p["short_names"].append(short or flat)
        if fn.get("description"):
            p["descriptions"].append(fn["description"][:160])
    for srv, p in packs.items():
        spec = specs.get(srv) or {}
        cat_desc = ""
        if catalog_lookup and spec.get("catalog"):
            entry = catalog_lookup(spec["catalog"])
            if entry:
                cat_desc = entry.get("description") or ""
        desc = spec.get("description") or cat_desc
        if not desc:
            sample = ", ".join(p["short_names"][:5])
            if len(p["short_names"]) > 5:
                sample += ", +%d more" % (len(p["short_names"]) - 5)
            desc = sample
        p["summary"] = str(desc).strip()[:200]
    return packs


class HeuristicDecisionRouter:
    """Deterministic zero-latency tool & skill router used when no local
    decision model is configured (or as a fallback if the decision model fails)."""

    def decide(self, query: str, packs: dict[str, dict], skills: list[dict] | None = None,
               pinned_servers: set[str] | None = None, max_packs: int = 2) -> dict:
        pinned = set(pinned_servers or ())
        q_low = (query or "").lower()
        q_toks = tokenize(query)
        scored = []
        for srv, p in (packs or {}).items():
            if srv in pinned:
                continue
            score = 0.0
            srv_low = srv.lower()
            # Direct mention of the server/tool pack name (e.g. "burp", "artex", "playwright")
            if re.search(r"(?<![a-z0-9])" + re.escape(srv_low) + r"(?![a-z0-9])", q_low):
                score += 10.0
            for short in p.get("short_names") or []:
                s_low = short.lower()
                if len(s_low) >= 4 and s_low in q_low:
                    score += 5.0
            hay_toks = tokenize(" ".join([srv, p.get("summary") or ""]
                                         + (p.get("short_names") or [])
                                         + (p.get("descriptions") or [])))
            overlap = q_toks & hay_toks
            score += len(overlap) * 1.5
            if score >= 3.0:
                scored.append((score, srv))
        scored.sort(key=lambda x: (-x[0], x[1]))
        chosen_servers = [srv for _, srv in scored[:max_packs]]

        chosen_skills = []
        for sk in skills or []:
            name = (sk.get("name") or "").strip()
            if not name:
                continue
            sk_score = 0.0
            if name.lower() in q_low:
                sk_score += 8.0
            sk_toks = tokenize(" ".join([name, sk.get("description") or "", sk.get("whenToUse") or ""]))
            sk_score += len(q_toks & sk_toks) * 1.5
            if sk_score >= 4.5:
                chosen_skills.append((sk_score, name))
        chosen_skills.sort(key=lambda x: (-x[0], x[1]))
        return {
            "servers": chosen_servers,
            "skills": [n for _, n in chosen_skills[:2]],
            "router": "heuristic",
        }


class ModelDecisionRouter:
    """Uses a small local model (`roles.decision`) to pick relevant tool packs
    and skills in a tiny single-shot JSON call. Compatible drop-in replacement
    for HeuristicDecisionRouter; falls back cleanly on error."""

    def __init__(self, ask_fn, fallback: HeuristicDecisionRouter | None = None):
        self.ask_fn = ask_fn
        self.fallback = fallback or HeuristicDecisionRouter()

    def decide(self, query: str, packs: dict[str, dict], skills: list[dict] | None = None,
               pinned_servers: set[str] | None = None, max_packs: int = 3) -> dict:
        pinned = set(pinned_servers or ())
        candidates = {k: v for k, v in (packs or {}).items() if k not in pinned}
        if not candidates or not (query or "").strip():
            return {"servers": [], "skills": [], "router": "decision_model"}
        pack_lines = [
            "- %s (%d tools): %s" % (srv, len(p["tools"]), p["summary"][:140])
            for srv, p in sorted(candidates.items())
        ]
        skill_lines = [
            "- %s: %s" % (sk["name"], ((sk.get("whenToUse") or sk.get("description") or ""))[:120])
            for sk in (skills or [])[:25] if sk.get("name")
        ]
        prompt = (
            "Pick ONLY the tool packs (and optional skills) needed for the user's request.\n"
            "Sandboxed bash/terminal is already available by default.\n"
            "Reply with strict JSON only: {\"servers\": [\"name\"], \"skills\": [\"name\"]}\n\n"
            "Tool packs:\n" + "\n".join(pack_lines)
        )
        if skill_lines:
            prompt += "\n\nSkills:\n" + "\n".join(skill_lines)
        prompt += "\n\nUser request:\n" + (query or "")[:1200]
        try:
            raw = self.ask_fn(prompt) or ""
            m = re.search(r"\{[\s\S]*\}", raw)
            obj = json.loads(m.group(0) if m else raw)
            if not isinstance(obj, dict):
                raise ValueError("decision reply is not an object")
            valid_servers = [s for s in (obj.get("servers") or [])
                             if isinstance(s, str) and s in candidates][:max_packs]
            valid_skill_names = {sk.get("name") for sk in (skills or []) if sk.get("name")}
            valid_skills = [s for s in (obj.get("skills") or [])
                            if isinstance(s, str) and s in valid_skill_names][:3]
            return {"servers": valid_servers, "skills": valid_skills, "router": "decision_model"}
        except Exception:  # noqa: BLE001 - never block a turn on the router model
            return self.fallback.decide(query, packs, skills=skills,
                                        pinned_servers=pinned, max_packs=max_packs)


def build_meta_tool(unloaded_packs: dict[str, dict]) -> dict:
    """One compact (~90-token) tool definition allowing the model to activate
    any unloaded MCP tool pack mid-turn without upfront schema bloat."""
    listing = "; ".join(
        "%s (%d tools: %s)" % (srv, len(p["tools"]), p["summary"][:90])
        for srv, p in sorted(unloaded_packs.items())
    )
    return {
        "type": "function",
        "function": {
            "name": META_TOOL_NAME,
            "description": (
                "Load additional MCP tool packs into this turn when you need their tools. "
                "Available unloaded packs: " + listing[:900]
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "packs": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Names of tool packs to activate (e.g. [\"burp\"]).",
                    },
                    "search": {
                        "type": "string",
                        "description": "Optional keyword to match tool names/descriptions across unloaded packs.",
                    },
                },
            },
        },
    }


def resolve_meta_call(args: dict, unloaded_packs: dict[str, dict]) -> tuple[list[str], str]:
    """Handle a `bb__use_tools` call: returns (activated_pack_names, message_for_model)."""
    args = args if isinstance(args, dict) else {}
    wanted = [str(x).strip() for x in (args.get("packs") or []) if str(x).strip()]
    if isinstance(args.get("pack"), str) and args["pack"].strip():
        wanted.append(args["pack"].strip())
    search = str(args.get("search") or "").strip().lower()
    activated = []
    for name in wanted:
        low = name.lower()
        for srv in unloaded_packs:
            if srv.lower() == low and srv not in activated:
                activated.append(srv)
    if search:
        q_toks = tokenize(search)
        for srv, p in sorted(unloaded_packs.items()):
            if srv in activated:
                continue
            hay = " ".join([srv, p.get("summary") or ""] + p.get("short_names", []) + p.get("descriptions", [])).lower()
            if search in hay or (q_toks and (q_toks & tokenize(hay))):
                activated.append(srv)
    if not activated:
        avail = ", ".join(sorted(unloaded_packs)) or "none"
        return [], "No matching unloaded tool packs found. Available packs: %s" % avail
    lines = []
    for srv in activated:
        names = ", ".join(srv + "__" + s for s in unloaded_packs[srv]["short_names"][:25])
        lines.append("Activated %s (%d tools): %s" % (srv, len(unloaded_packs[srv]["tools"]), names))
    lines.append("You may now call these tools directly.")
    return activated, "\n".join(lines)


def select_turn_tools(
    all_defs: list[dict],
    *,
    mode: str = "smart",
    query: str = "",
    terminal_names: set[str] | None = None,
    core_servers: set[str] | None = None,
    pinned_servers: set[str] | None = None,
    activated_servers: set[str] | None = None,
    skill_tool_patterns: list[str] | None = None,
    prior_used_tools: set[str] | None = None,
    specs: dict | None = None,
    catalog_lookup=None,
    router=None,
    soft_budget: int = DEFAULT_SOFT_BUDGET,
    auto_cap: int = DEFAULT_AUTO_CAP,
) -> tuple[list[dict], dict]:
    """Select the OpenAI tool schemas for one hop, avoiding context bloat.

    Returns `(selected_defs, info)` where `info` reports `active_servers`,
    `unloaded_servers`, `router`, and `meta_added`.
    """
    if not all_defs:
        return [], {"active_servers": [], "unloaded_servers": [], "router": "none", "meta_added": False}

    packs = summarize_packs(all_defs, specs=specs, catalog_lookup=catalog_lookup)
    all_names = [t["function"]["name"] for t in all_defs]

    # Full mode or small toolsets with no explicit pack scoping: zero overhead, send as-is
    explicit_scoping = bool(pinned_servers)
    if mode == "all" or (len(all_defs) <= soft_budget and not explicit_scoping
                         and not any((specs or {}).get(s, {}).get("on_demand") for s in packs)):
        return list(all_defs), {
            "active_servers": sorted(packs),
            "unloaded_servers": [],
            "router": "direct",
            "meta_added": False,
        }

    keep_servers: set[str] = set(pinned_servers or ()) | set(activated_servers or ())
    # 1. Sandboxed Bash / terminal is always included by default when enabled
    for tname in terminal_names or ():
        srv = server_of(tname)
        if srv in packs:
            keep_servers.add(srv)
    # 1b. So are the app's other own servers (jobs): a handful of tools, and the app's own features. One the
    #     user marked on-demand waits behind the loader like any other; and they do not count against the
    #     room the router has for the packs it picks (step 4)
    core_kept = set()
    for srv in core_servers or ():
        if srv in packs and srv not in keep_servers and not ((specs or {}).get(srv) or {}).get("on_demand"):
            keep_servers.add(srv)
            core_kept.add(srv)
    # 2. Servers already used earlier in this session stay warm
    for tname in prior_used_tools or ():
        srv = server_of(tname)
        if srv in packs:
            keep_servers.add(srv)
    # 3. Tools explicitly declared by attached skills
    skill_exact = match_skill_tools(skill_tool_patterns or [], all_names)
    for tname in skill_exact:
        srv = server_of(tname)
        if srv in packs:
            keep_servers.add(srv)

    # 4. Decision router (local decision model if configured, else fast heuristic)
    rtr = router or HeuristicDecisionRouter()
    decision = rtr.decide(query, packs, pinned_servers=keep_servers)
    cur_count = sum(len(packs[s]["tools"]) for s in keep_servers if s in packs and s not in core_kept)
    for srv in decision.get("servers") or []:
        if srv in packs and srv not in keep_servers:
            if cur_count + len(packs[srv]["tools"]) <= max(auto_cap, cur_count + 1) or not (keep_servers - core_kept):
                keep_servers.add(srv)
                cur_count += len(packs[srv]["tools"])

    selected = [t for t in all_defs
                if server_of(t["function"]["name"]) in keep_servers
                or t["function"]["name"] in skill_exact]
    unloaded = {srv: p for srv, p in packs.items() if srv not in keep_servers}
    meta_added = False
    if unloaded:
        selected.append(build_meta_tool(unloaded))
        meta_added = True
    return selected, {
        "active_servers": sorted(keep_servers),
        "unloaded_servers": sorted(unloaded),
        "router": decision.get("router") or "heuristic",
        "meta_added": meta_added,
    }
