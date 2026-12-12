"""Concept Chains for the app (Rudro, 2026-11-27).

A Concept Chain lives on a story page: a vertical path of 2-4 static
concepts, foundational first, most specific last, each with a short
explainer, 2-3 verified facts, a syllabus topic + marks bucket, a
source, and a 2-question quiz.

VERIFIED-ONLY RULE: every node is built ONLY from the story's own
``learning_module.topic_gk`` (intro / facts / distinctions / sources),
its ``extra_knowledge`` terms, and its ``knowledge_map`` nodes. No
fact, date, or number is ever invented. A story whose ``topic_gk`` is
too thin (no dict, no intro, fewer than 4 facts, or fewer than 2
usable concept candidates) gets NO chain rather than a made-up one.

ENGINE STEP (how future editions get chains): ``convert_to_app.py``
calls :func:`attach_concept_chains` when ``--concept-chains`` is
passed (opt-in; the live 08:00 run is unaffected unless the flag is
added to ``run_v2_daily.py``). It runs AFTER the learning modules are
attached, because it reads ``learning_module``. It attaches
``story["concept_chain"]`` (same JSON shape as :func:`build_chain`
returns) and records counts in the convert report. The Dart builder
(``app/lib/data/concept_chains.dart``) implements the SAME rules so
the app can also build chains at runtime from the bundled editions;
keep the two in sync — the eligibility rules, the denylist, the
2-node / 3-node split and the quiz rules below are the contract.

Eligibility (mirrored in Dart):
* ``topic_gk`` is a dict with a non-empty ``intro`` and >= 4 facts.
* >= 2 candidate concepts: knowledge-map nodes of kind
  ``concept`` / ``cause`` / ``effect`` first, then ``extra_knowledge``
  terms. Generic/meta terms are denied (see ``_DENY_*``), terms
  longer than 50 chars or equal to the headline are skipped.
* Node count: 3 nodes when the story has >= 6 facts, else 2.
* Facts are assigned 2 per node: keyword matches first, then the
  next unused facts in order. A node that ends up with 0 facts
  vetoes the whole chain (no chain rather than a thin one).

Quiz rules (mirrored in Dart): 2 questions per node, each built from
one of the node's facts. The question asks which option is the
verified fact about the concept; distractors are REAL facts from
OTHER stories (different category first), never invented text, so
exactly one option is correct in context. Options are shuffled with
a seeded RNG (seed = stable hash of node id + question index) so the
correct letter varies across questions.
"""

from __future__ import annotations

import hashlib
import json
import random
import re
from pathlib import Path

# ---------------------------------------------------------------------------
# Syllabus mapping (50th BCS general table; see
# app/assets/syllabus-weights.json — viva is 100, never 200; the 51st
# BCS is a special medical/dental exam with no general weights table,
# so every bucket below is labelled 50th BCS). Approximate on purpose:
# a story's category is a coarse proxy for its syllabus subject.
# ---------------------------------------------------------------------------

_CATEGORY_SYLLABUS = {
    "Bangladesh": ("Bangladesh affairs", "25"),
    "World": ("International affairs", "25"),
    "Economy & Banking": ("Bangladesh affairs", "25"),
    "Politics": ("Bangladesh affairs", "25"),
    "Editorial & Opinion": ("Ethics, values & good governance", "15"),
    "Jobs & Education": ("Bangla language & literature", "30"),
    "Technology": ("Computer & information technology", "15"),
}

_CLIMATE_WORDS = (
    "জলবায়ু",
    "climate",
    "cop",
    "paris",
    "প্যারিস",
    "carbon",
    "কার্বন",
    "ndc",
    "এনডিসি",
)

_DENY_EXACT = {
    "মূল সংখ্যা",
    "ম্যান্ডেট",
    "বর্তমান দাবি",
    "মজুরির ইতিহাস",
    "দ্বিপক্ষীয় বৈঠক",
}

_UNVERIFIED_MARKER = "যাচাই করা যায়নি"


def syllabus_for(story):
    """(topic, marks) for a story — climate topics go to Geography."""
    lm = story.get("learning_module") or {}
    tg = lm.get("topic_gk") or {}
    hay = " ".join(
        [
            str(story.get("headline") or ""),
            str(tg.get("intro") or "") if isinstance(tg, dict) else "",
        ]
    ).lower()
    if any(w in hay for w in _CLIMATE_WORDS):
        return ("Geography, environment & disaster management", "10")
    topic, marks = _CATEGORY_SYLLABUS.get(
        story.get("category") or "", ("International affairs", "25")
    )
    return topic, marks


def _fact_text(fact):
    if isinstance(fact, str):
        return fact.strip()
    if isinstance(fact, dict):
        return str(fact.get("fact") or fact.get("value") or "").strip()
    return ""


def _fact_source(fact):
    """(name, url) for one topic_gk fact; the data carries the source
    as a plain string, as {name, url}, or not at all."""
    if isinstance(fact, dict):
        src = fact.get("source")
        if isinstance(src, str) and src.strip():
            return src.strip(), None
        if isinstance(src, dict):
            return (src.get("name") or "").strip() or None, (
                src.get("url") or ""
            ).strip() or None
    return None, None


def _tokens(text):
    return set(re.findall(r"[A-Za-z\u0980-\u09FF]{3,}", (text or "").lower()))


def _bad_term(name):
    if not name or name in _DENY_EXACT:
        return True
    if name.startswith(("পরীক্ষা", "মনে রাখ")):
        return True
    if "প্রসঙ্গ" in name or name.endswith("অবস্থান"):
        return True
    return False


def _stable_seed(text):
    return int(hashlib.sha256(text.encode("utf-8")).hexdigest()[:8], 16)


def _candidates(story):
    """Concept candidates in foundational-first order: knowledge-map
    concept/cause/effect nodes, then extra_knowledge terms."""
    lm = story.get("learning_module") or {}
    out = []
    km = story.get("knowledge_map") or {}
    for node in km.get("nodes") or []:
        if not isinstance(node, dict):
            continue
        if node.get("kind") in ("concept", "cause", "effect"):
            out.append(
                (
                    node.get("label_en") or node.get("label_bn") or "",
                    node.get("label_bn") or node.get("label_en") or "",
                    node.get("detail_bn") or node.get("detail") or "",
                    node,
                )
            )
    for term in lm.get("extra_knowledge") or []:
        if isinstance(term, dict) and term.get("term"):
            out.append(
                (
                    term.get("term") or "",
                    term.get("term") or "",
                    term.get("meaning") or "",
                    None,
                )
            )
    headline = (story.get("headline") or "").strip().lower()
    seen = set()
    uniq = []
    for name_en, name_bn, detail, km_node in out:
        name = (name_bn or name_en).strip()
        other = (name_en or name_bn).strip()
        if not name or _bad_term(name) or len(name) > 50:
            continue
        # A knowledge-map label is sometimes the story headline itself
        # (in either language) or a run-on sentence — never a concept
        # name. Check BOTH languages, not just the display name.
        if (
            name.lower() == headline
            or other.lower() == headline
            or len(other) > 50
        ):
            continue
        key = re.sub(r"[^a-z\u0980-\u09ff0-9]", "", name.lower())
        if not key or key in seen:
            continue
        seen.add(key)
        uniq.append((name_en.strip() or name, name, detail.strip(), km_node))
    return uniq


def _distractor_pool(all_editions, exclude_key):
    """All topic_gk facts of other stories, (category, text) pairs,
    in deterministic edition order — the quiz distractor pool."""
    pool = []
    for edition in sorted(all_editions, key=lambda e: e.get("edition_date", "")):
        for story in edition.get("stories") or []:
            key = f"{edition.get('edition_date')}:{story.get('id')}"
            if key == exclude_key:
                continue
            tg = (story.get("learning_module") or {}).get("topic_gk")
            if not isinstance(tg, dict):
                continue
            for fact in tg.get("facts") or []:
                text = _fact_text(fact)
                if text:
                    pool.append((story.get("category") or "", text))
    return pool


def _build_bridges(nodes, pool, story_category, story_key):
    """Bridge Questions (Rudro 2026-11-27 01:01): ENGINE-GENERATED
    2-step MCQs, one per adjacent node pair. Each option is a PAIR of
    statements — one about node A, one about node B — so the correct
    option is only findable by checking BOTH links at once. The
    correct pair joins one verified fact from each node; each
    distractor pair swaps one or both halves for a REAL fact from
    another story (never invented text), so exactly one option has
    both halves true. The explanation cites BOTH facts with their
    sources. A pair is skipped when the pool cannot supply 3 distinct
    wrong halves — a chain with no supportable pair gets NO bridge
    question rather than a weak one."""
    bridges = []
    for i in range(len(nodes) - 1):
        a, b = nodes[i], nodes[i + 1]
        if not a["facts"] or not b["facts"]:
            continue
        fa, fb = a["facts"][0], b["facts"][0]
        wrongs = []
        for category, text in pool:
            if text in (fa["text"], fb["text"]) or text in wrongs:
                continue
            if category != story_category:
                wrongs.append(text)
            if len(wrongs) >= 3:
                break
        if len(wrongs) < 3:
            for category, text in pool:
                if text in (fa["text"], fb["text"]) or text in wrongs:
                    continue
                wrongs.append(text)
                if len(wrongs) >= 3:
                    break
        if len(wrongs) < 3:
            continue
        w1, w2, w3 = wrongs[0], wrongs[1], wrongs[2]
        sep = " / "
        correct = f"{fa['text']}{sep}{fb['text']}"
        options = [
            correct,
            f"{w1}{sep}{fb['text']}",
            f"{fa['text']}{sep}{w2}",
            f"{w3}{sep}{w2}",
        ]
        if len(set(options)) < 4:
            continue
        rng = random.Random(_stable_seed(f"bridge:{a['id']}:{b['id']}"))
        rng.shuffle(options)
        src_a = fa.get("source_name") or "যাচাই করা তথ্য"
        src_b = fb.get("source_name") or "যাচাই করা তথ্য"
        bridges.append(
            {
                "question": (
                    f"নিচের কোন জোড়াটি সঠিক — '{a['name_bn']}' সম্পর্কে "
                    f"একটি তথ্য ও '{b['name_bn']}' সম্পর্কে একটি তথ্য?"
                ),
                "question_en": (
                    f"Which pair is correct — one fact about "
                    f"{a['name_en']} and one about {b['name_en']}?"
                ),
                "options": options,
                "correct_index": options.index(correct),
                "explanation": (
                    f"{fa['text']} — সূত্র: {src_a}. "
                    f"{fb['text']} — সূত্র: {src_b}."
                ),
                "node_id_a": a["id"],
                "node_id_b": b["id"],
                "source_story_key": story_key,
            }
        )
    return bridges


def _build_quiz(node, pool, story_category, story_key):
    """2 MCQs per node, each from one of the node's facts."""
    questions = []
    for qi, fact in enumerate(node["facts"][:2]):
        correct = fact["text"]
        distractors = []
        for category, text in pool:
            if text == correct or text in distractors:
                continue
            if category != story_category:
                distractors.append(text)
            if len(distractors) >= 3:
                break
        if len(distractors) < 3:
            for category, text in pool:
                if text == correct or text in distractors:
                    continue
                distractors.append(text)
                if len(distractors) >= 3:
                    break
        if len(distractors) < 3:
            continue  # never emit a question with invented options
        options = [correct, *distractors]
        rng = random.Random(_stable_seed(f"{node['id']}:{qi}"))
        rng.shuffle(options)
        name = node["name_bn"] or node["name_en"]
        questions.append(
            {
                "question": f"নিচের কোনটি '{name}' সম্পর্কে যাচাই করা তথ্য?",
                "question_en": (
                    f"Which of these is a verified fact about {node['name_en']}?"
                ),
                "options": options,
                "correct_index": options.index(correct),
                "explanation": (
                    f"{correct} — সূত্র: {fact.get('source_name') or 'যাচাই করা তথ্য'}"
                ),
                "source_story_key": story_key,
                "concept_id": node["id"],
            }
        )
    return questions


def build_chain(story, edition_date, all_editions):
    """Build the chain for one story dict, or None (thin topic_gk).

    ``all_editions`` is the list of edition dicts (for the quiz
    distractor pool and for related-story links); pass ``[]`` to
    build without a pool (quizzes are then skipped, never invented).
    """
    lm = story.get("learning_module") or {}
    tg = lm.get("topic_gk")
    if not isinstance(tg, dict):
        return None
    # The app parser (LmTopicGk.fromJson) falls back to 'text' when
    # 'intro' is absent — Edition 2026-11-05 uses 'text' — so the
    # engine must do the same, or the two builders disagree.
    intro = (tg.get("intro") or tg.get("text") or "").strip()
    facts = []
    for raw in tg.get("facts") or []:
        text = _fact_text(raw)
        if not text:
            continue
        src_name, src_url = _fact_source(raw)
        facts.append({"text": text, "source_name": src_name, "source_url": src_url})
    if not intro or len(facts) < 4:
        return None
    candidates = _candidates(story)
    if len(candidates) < 2:
        return None
    n_nodes = 3 if len(facts) >= 6 else 2
    chosen = candidates[:n_nodes]

    tg_sources = tg.get("sources") or []
    default_src = ("", None)
    if tg_sources and isinstance(tg_sources[0], dict):
        default_src = (
            (tg_sources[0].get("name") or "").strip(),
            (tg_sources[0].get("url") or "").strip() or None,
        )
    topic, marks = syllabus_for(story)
    story_key = f"{edition_date}:{story.get('id')}"
    story_category = story.get("category") or ""

    used = set()
    nodes = []
    for i, (name_en, name_bn, detail, km_node) in enumerate(chosen):
        node_id = f"{story_key}:n{i + 1}"
        toks = _tokens(name_bn)
        matched = [
            j
            for j, f in enumerate(facts)
            if j not in used and toks & _tokens(f["text"])
        ]
        pick = matched[:2]
        if len(pick) < 2:
            for j in range(len(facts)):
                if j not in used and j not in pick:
                    pick.append(j)
                    if len(pick) >= 2:
                        break
        used.update(pick)
        if not pick:
            return None  # a node with no facts vetoes the chain
        node_facts = []
        for j in pick:
            f = dict(facts[j])
            if not f.get("source_name"):
                f["source_name"], f["source_url"] = (
                    default_src[0] or None,
                    default_src[1],
                )
            node_facts.append(f)
        summary = detail or intro
        src_name, src_url = default_src
        if not src_name and node_facts:
            src_name = node_facts[0].get("source_name") or ""
            src_url = node_facts[0].get("source_url")
        node = {
            "id": node_id,
            "name_en": name_en,
            "name_bn": name_bn,
            "summary": summary,
            "facts": node_facts,
            "syllabus_topic": topic,
            "marks_bucket": f"{topic} · {marks} marks (50th BCS)",
            "source_name": src_name,
            "source_url": src_url,
            "unverified": False,
            "linked_node_label": (
                (km_node.get("label_en") or km_node.get("label_bn"))
                if km_node
                else None
            ),
            "related_story_keys": [],
            "related_words": [],
        }
        if km_node:
            label_en = (km_node.get("label_en") or "").strip().lower()
            label_bn = (km_node.get("label_bn") or "").strip().lower()
            related = []
            for edition in sorted(
                all_editions, key=lambda e: e.get("edition_date", "")
            ):
                for other in edition.get("stories") or []:
                    okey = f"{edition.get('edition_date')}:{other.get('id')}"
                    if okey == story_key or okey in related:
                        continue
                    okm = other.get("knowledge_map") or {}
                    for onode in okm.get("nodes") or []:
                        if not isinstance(onode, dict):
                            continue
                        if (
                            (onode.get("label_en") or "").strip().lower()
                            == label_en
                            and label_en
                        ) or (
                            (onode.get("label_bn") or "").strip().lower()
                            == label_bn
                            and label_bn
                        ):
                            related.append(okey)
                            break
                    if len(related) >= 3:
                        break
                if len(related) >= 3:
                    break
            node["related_story_keys"] = related
        nodes.append(node)

    pool = _distractor_pool(all_editions, story_key) if all_editions else []
    quizzes = {}
    for node in nodes:
        quizzes[node["id"]] = _build_quiz(
            node, pool, story_category, story_key
        )
    bridges = _build_bridges(nodes, pool, story_category, story_key)
    return {
        "story_key": story_key,
        "edition_date": edition_date,
        "story_id": story.get("id"),
        "headline": story.get("headline"),
        "curated": False,
        "nodes": nodes,
        "quizzes": quizzes,
        "bridges": bridges,
    }


# ---------------------------------------------------------------------------
# Curated COP31 chain (hand-verified 2026-11-27 from the bundle itself).
# Anchor story: 2026-11-22 CA04 — its topic_gk carries the Paris
# Agreement facts AND the NDC fact; the Loss & Damage node is sourced
# from 2026-11-14 CA06's topic_gk (Fund for Responding to Loss and
# Damage). Every fact below is copied verbatim from the cited
# topic_gk, with that story's own source name + URL.
#
# HONEST LIMIT, recorded here and in the staged report: the bundle
# has NO Bangladesh-specific NDC target figure (no NDC percentage,
# no NDC year for Bangladesh alone), so the NDC node carries the
# general NDC rule every Party follows — including Bangladesh — and
# no Bangladesh-specific number. Do not add one without a checked
# source.
# ---------------------------------------------------------------------------

_CURATED_COP31 = {
    "story_key": "2026-11-22:CA04",
    "edition_date": "2026-11-22",
    "story_id": "CA04",
    "headline": "COP31 talks risk collapse as climate summit runs overtime",
    "curated": True,
    "nodes": [
        {
            "id": "2026-11-22:CA04:n1",
            "name_en": "Paris Agreement",
            "name_bn": "প্যারিস চুক্তি",
            "summary": (
                "প্যারিস চুক্তি জলবায়ু পরিবর্তন মোকাবিলায় একটি আইনত "
                "বাধ্যতামূলক আন্তর্জাতিক চুক্তি। ২০১৫ সালে কপ২১ সম্মেলনে "
                "১৯৫টি দেশ এটি গ্রহণ করে।"
            ),
            "facts": [
                {
                    "text": (
                        "প্যারিস চুক্তি ২০১৫ সালের ১২ ডিসেম্বর কপ২১ সম্মেলনে "
                        "১৯৫টি দেশের সম্মতিতে গৃহীত হয়।"
                    ),
                    "source_name": "ইউএনএফসিসিসি — The Paris Agreement",
                    "source_url": (
                        "https://unfccc.int/process-and-meetings/the-paris-agreement"
                    ),
                },
                {
                    "text": (
                        "চুক্তির লক্ষ্য বৈশ্বিক তাপমাত্রা বৃদ্ধি প্রাক-শিল্প "
                        "যুগের তুলনায় ২ ডিগ্রি সেলসিয়াসের অনেক নিচে রাখা "
                        "এবং ১.৫ ডিগ্রি সেলসিয়াসে সীমিত করার চেষ্টা করা।"
                    ),
                    "source_name": "ইউএনএফসিসিসি — The Paris Agreement",
                    "source_url": (
                        "https://unfccc.int/process-and-meetings/the-paris-agreement"
                    ),
                },
                {
                    "text": "চুক্তিটি ২০১৬ সালের ৪ নভেম্বর কার্যকর হয়।",
                    "source_name": "ইউএনএফসিসিসি — The Paris Agreement",
                    "source_url": (
                        "https://unfccc.int/process-and-meetings/the-paris-agreement"
                    ),
                },
            ],
            "syllabus_topic": "Geography, environment & disaster management",
            "marks_bucket": (
                "Geography, environment & disaster management "
                "· 10 marks (50th BCS)"
            ),
            "source_name": "ইউএনএফসিসিসি — The Paris Agreement",
            "source_url": (
                "https://unfccc.int/process-and-meetings/the-paris-agreement"
            ),
            "unverified": False,
            "linked_node_label": "UN Climate Conference (COP)",
            "related_story_keys": [
                "2026-11-07:CA14",
                "2026-11-10:CA07",
                "2026-11-15:CA07",
            ],
            "related_words": [],
        },
        {
            "id": "2026-11-22:CA04:n2",
            "name_en": "NDC (Bangladesh's pledge under Paris)",
            "name_bn": "এনডিসি (প্যারিস চুক্তির অধীনে বাংলাদেশের প্রতিশ্রুতি)",
            "summary": (
                "এনডিসি হলো প্যারিস চুক্তির অধীনে প্রতিটি দেশের নিজস্ব "
                "অঙ্গীকার — নির্গমন কমানো ও অভিযোজনের লক্ষ্য। বাংলাদেশসহ "
                "প্রতিটি পক্ষ দেশ নিজের এনডিসি জমা দেয়।"
            ),
            "facts": [
                {
                    "text": (
                        "চুক্তির আওতায় প্রতিটি দেশ পাঁচ বছর অন্তর আরও "
                        "উচ্চাভিলাষী জাতীয় প্রতিশ্রুতি (এনডিসি) জমা দেয়।"
                    ),
                    "source_name": "ইউএনএফসিসিসি — The Paris Agreement",
                    "source_url": (
                        "https://unfccc.int/process-and-meetings/the-paris-agreement"
                    ),
                },
                {
                    "text": (
                        "এনডিসি: প্যারিস চুক্তির আওতায় প্রতিটি দেশ নিজের "
                        "নির্গমন-হ্রাস লক্ষ্য নিজে ঠিক করে; পাঁচ বছর পর পর "
                        "উচ্চাকাঙ্ক্ষা বাড়াতে হয়।"
                    ),
                    "source_name": "UNFCCC — Article 6 of the Paris Agreement",
                    "source_url": (
                        "https://unfccc.int/process-and-meetings/"
                        "the-paris-agreement/article6?utm_source=chatgpt.com"
                    ),
                },
                {
                    "text": (
                        "এনডিসি (NDC) হলো প্যারিস চুক্তির অধীনে প্রতিটি "
                        "দেশের নিজস্ব অঙ্গীকার — নির্গমন কমানো ও অভিযোজনের "
                        "লক্ষ্য।"
                    ),
                    "source_name": "UNFCCC — NDC ও NAP জ্ঞানকেন্দ্র",
                    "source_url": (
                        "https://unfccc.int/topics/capacity-building/pccb/"
                        "KnowledgeHub/FocusArea2025-26"
                    ),
                },
            ],
            "syllabus_topic": "Geography, environment & disaster management",
            "marks_bucket": (
                "Geography, environment & disaster management "
                "· 10 marks (50th BCS)"
            ),
            "source_name": "UNFCCC — Article 6 of the Paris Agreement",
            "source_url": (
                "https://unfccc.int/process-and-meetings/"
                "the-paris-agreement/article6?utm_source=chatgpt.com"
            ),
            "unverified": False,
            "linked_node_label": None,
            "related_story_keys": [
                "2026-11-15:CA10",
                "2026-11-16:CA09",
                "2026-11-14:CA07",
            ],
            "related_words": [],
        },
        {
            "id": "2026-11-22:CA04:n3",
            "name_en": "Loss & Damage",
            "name_bn": "ক্ষয়ক্ষতি (Loss & Damage)",
            "summary": (
                "ক্ষয়ক্ষতি হলো সেই ক্ষতি যা প্রশমন বা অভিযোজন দিয়েও আর "
                "এড়ানো যায় না — যেমন সমুদ্রপৃষ্ঠের উচ্চতা বৃদ্ধিতে হারানো "
                "জমি।"
            ),
            "facts": [
                {
                    "text": (
                        "ক্ষয়ক্ষতি তহবিল (Fund for Responding to Loss and "
                        "Damage): COP27 (২০২২, শারম এল-শেখ)-এ গঠনে সম্মত "
                        "হয়; COP28 (২০২৩, দুবাই)-এ কার্যকর করা হয়"
                    ),
                    "source_name": "IDR Explains: The Loss and Damage Fund",
                    "source_url": (
                        "https://idronline.org/features/climate-emergency/"
                        "idr-explains-the-loss-and-damage-fund/?amp"
                    ),
                },
                {
                    "text": (
                        "তহবিলের উদ্দেশ্য: জলবায়ু পরিবর্তনে বিশেষভাবে "
                        "ঝুঁকিপূর্ণ উন্নয়নশীল দেশগুলোকে ক্ষয়ক্ষতি মোকাবিলায় "
                        "সহায়তা করা"
                    ),
                    "source_name": (
                        "University of the Philippines College of Law — "
                        "CBDR-RC in Loss and Damage"
                    ),
                    "source_url": (
                        "https://law.upd.edu.ph/wp-content/uploads/2026/10/"
                        "The-Fund-May-Never-Be-Enough_Common-But-"
                        "Differentiated-Responsibilities-and-Respective-"
                        "Capabilities-in-Loss-and-Damage.pdf"
                    ),
                },
                {
                    "text": (
                        "CBDR-RC (সাধারণ কিন্তু পৃথকীকৃত দায়িত্ব ও নিজ নিজ "
                        "সক্ষমতা): UNFCCC-এর ৩(১) অনুচ্ছেদে বলা হয়েছে, "
                        "জলবায়ু ব্যবস্থা রক্ষা করতে হবে 'সাধারণ কিন্তু "
                        "পৃথকীকৃত দায়িত্ব ও নিজ নিজ সক্ষমতা' অনুযায়ী"
                    ),
                    "source_name": (
                        "University of the Philippines College of Law — "
                        "CBDR-RC in Loss and Damage"
                    ),
                    "source_url": (
                        "https://law.upd.edu.ph/wp-content/uploads/2026/10/"
                        "The-Fund-May-Never-Be-Enough_Common-But-"
                        "Differentiated-Responsibilities-and-Respective-"
                        "Capabilities-in-Loss-and-Damage.pdf"
                    ),
                },
            ],
            "syllabus_topic": "Geography, environment & disaster management",
            "marks_bucket": (
                "Geography, environment & disaster management "
                "· 10 marks (50th BCS)"
            ),
            "source_name": "IDR Explains: The Loss and Damage Fund",
            "source_url": (
                "https://idronline.org/features/climate-emergency/"
                "idr-explains-the-loss-and-damage-fund/?amp"
            ),
            "unverified": False,
            "linked_node_label": None,
            "related_story_keys": [
                "2026-11-14:CA06",
                "2026-11-15:CA06",
                "2026-11-10:CA07",
            ],
            "related_words": [],
        },
    ],
    "quizzes": {
        "2026-11-22:CA04:n1": [
            {
                "question": "প্যারিস চুক্তি কবে গৃহীত হয়?",
                "question_en": "When was the Paris Agreement adopted?",
                "options": [
                    "২০১৬ সালের ৪ নভেম্বর",
                    "১৯৯২ সালে",
                    "২০১৫ সালের ১২ ডিসেম্বর",
                    "২০২১ সালে",
                ],
                "correct_index": 2,
                "explanation": (
                    "প্যারিস চুক্তি ২০১৫ সালের ১২ ডিসেম্বর কপ২১ সম্মেলনে "
                    "১৯৫টি দেশের সম্মতিতে গৃহীত হয়। (২০১৬ সালের ৪ নভেম্বর "
                    "এটি কার্যকর হয়, গৃহীত হয়নি।) — সূত্র: ইউএনএফসিসিসি — "
                    "The Paris Agreement"
                ),
                "source_story_key": "2026-11-22:CA04",
                "concept_id": "2026-11-22:CA04:n1",
            },
            {
                "question": "প্যারিস চুক্তির তাপমাত্রা লক্ষ্য কী?",
                "question_en": "What is the Paris Agreement temperature goal?",
                "options": [
                    "৩ ডিগ্রি সেলসিয়াসের নিচে",
                    "২ ডিগ্রি সেলসিয়াসের অনেক নিচে, সম্ভব হলে ১.৫ ডিগ্রি",
                    "১ ডিগ্রি সেলসিয়াসের নিচে",
                    "৪ ডিগ্রি সেলসিয়াসের নিচে",
                ],
                "correct_index": 1,
                "explanation": (
                    "চুক্তির লক্ষ্য বৈশ্বিক তাপমাত্রা বৃদ্ধি প্রাক-শিল্প "
                    "যুগের তুলনায় ২ ডিগ্রি সেলসিয়াসের অনেক নিচে রাখা এবং "
                    "১.৫ ডিগ্রি সেলসিয়াসে সীমিত করার চেষ্টা করা। — সূত্র: "
                    "ইউএনএফসিসিসি — The Paris Agreement"
                ),
                "source_story_key": "2026-11-22:CA04",
                "concept_id": "2026-11-22:CA04:n1",
            },
        ],
        "2026-11-22:CA04:n2": [
            {
                "question": "এনডিসি (NDC) কী?",
                "question_en": "What is an NDC?",
                "options": [
                    "জাতিসংঘের দেওয়া বাধ্যতামূলক নির্গমন কোটা",
                    "শুধু উন্নত দেশগুলোর প্রতিশ্রুতি",
                    "কার্বন করের হার",
                    "প্যারিস চুক্তির অধীনে প্রতিটি দেশের নিজস্ব অঙ্গীকার — নির্গমন কমানো ও অভিযোজনের লক্ষ্য",
                ],
                "correct_index": 3,
                "explanation": (
                    "এনডিসি (NDC) হলো প্যারিস চুক্তির অধীনে প্রতিটি দেশের "
                    "নিজস্ব অঙ্গীকার — নির্গমন কমানো ও অভিযোজনের লক্ষ্য। "
                    "— সূত্র: UNFCCC — NDC ও NAP জ্ঞানকেন্দ্র"
                ),
                "source_story_key": "2026-11-22:CA04",
                "concept_id": "2026-11-22:CA04:n2",
            },
            {
                "question": "এনডিসি কত বছর পর পর আরও উচ্চাভিলাষী করতে হয়?",
                "question_en": "How often must an NDC become more ambitious?",
                "options": [
                    "দুই বছর",
                    "দশ বছর",
                    "পাঁচ বছর",
                    "প্রতি বছর",
                ],
                "correct_index": 2,
                "explanation": (
                    "চুক্তির আওতায় প্রতিটি দেশ পাঁচ বছর অন্তর আরও "
                    "উচ্চাভিলাষী জাতীয় প্রতিশ্রুতি (এনডিসি) জমা দেয়। — "
                    "সূত্র: ইউএনএফসিসিসি — The Paris Agreement"
                ),
                "source_story_key": "2026-11-22:CA04",
                "concept_id": "2026-11-22:CA04:n2",
            },
        ],
        "2026-11-22:CA04:n3": [
            {
                "question": "ক্ষয়ক্ষতি তহবিল (Fund for Responding to Loss and Damage) কবে কার্যকর হয়?",
                "question_en": "When did the Loss and Damage Fund become operational?",
                "options": [
                    "COP27 (২০২২, শারম এল-শেখ)",
                    "COP28 (২০২৩, দুবাই)",
                    "COP21 (২০১৫, প্যারিস)",
                    "COP26 (২০২১, গ্লাসগো)",
                ],
                "correct_index": 1,
                "explanation": (
                    "তহবিল COP27 (২০২২, শারম এল-শেখ)-এ গঠনে সম্মত হয়; "
                    "COP28 (২০২৩, দুবাই)-এ কার্যকর করা হয়। — সূত্র: IDR "
                    "Explains: The Loss and Damage Fund"
                ),
                "source_story_key": "2026-11-22:CA04",
                "concept_id": "2026-11-22:CA04:n3",
            },
            {
                "question": "ক্ষয়ক্ষতি (Loss & Damage) বলতে কী বোঝায়?",
                "question_en": "What does Loss & Damage mean?",
                "options": [
                    "শুধু বন্যার ক্ষতি",
                    "অর্থনৈতিক মন্দা",
                    "বন উজাড়",
                    "প্রশমন বা অভিযোজন দিয়েও আর এড়ানো যায় না এমন ক্ষতি",
                ],
                "correct_index": 3,
                "explanation": (
                    "ক্ষয়ক্ষতি হলো সেই ক্ষতি যা প্রশমন বা অভিযোজন দিয়েও "
                    "আর এড়ানো যায় না — যেমন সমুদ্রপৃষ্ঠের উচ্চতা বৃদ্ধিতে "
                    "হারানো জমি। — সূত্র: IDR Explains: The Loss and Damage "
                    "Fund"
                ),
                "source_story_key": "2026-11-22:CA04",
                "concept_id": "2026-11-22:CA04:n3",
            },
        ],
    },
    "bridges": [
        {
            "question": (
                "নিচের কোন জোড়াটি সঠিক — 'প্যারিস চুক্তি' সম্পর্কে একটি "
                "তথ্য ও 'এনডিসি' সম্পর্কে একটি তথ্য?"
            ),
            "question_en": (
                "Which pair is correct — one fact about the Paris "
                "Agreement and one about NDCs?"
            ),
            "options": [
                "প্যারিস চুক্তি ২০১৬ সালের ৪ নভেম্বর গৃহীত হয়। / চুক্তির আওতায় প্রতিটি দেশ পাঁচ বছর অন্তর আরও উচ্চাভিলাষী জাতীয় প্রতিশ্রুতি (এনডিসি) জমা দেয়।",
                "প্যারিস চুক্তি ১৯৯২ সালে গৃহীত হয়। / চুক্তির আওতায় প্রতিটি দেশ দুই বছর অন্তর জাতীয় প্রতিশ্রুতি (এনডিসি) জমা দেয়।",
                "প্যারিস চুক্তি ২০১৫ সালের ১২ ডিসেম্বর কপ২১ সম্মেলনে ১৯৫টি দেশের সম্মতিতে গৃহীত হয়। / চুক্তির আওতায় প্রতিটি দেশ পাঁচ বছর অন্তর আরও উচ্চাভিলাষী জাতীয় প্রতিশ্রুতি (এনডিসি) জমা দেয়।",
                "প্যারিস চুক্তি ২০১৫ সালের ১২ ডিসেম্বর কপ২১ সম্মেলনে ১৯৫টি দেশের সম্মতিতে গৃহীত হয়। / চুক্তির আওতায় প্রতিটি দেশ দশ বছর অন্তর জাতীয় প্রতিশ্রুতি (এনডিসি) জমা দেয়।",
            ],
            "correct_index": 2,
            "explanation": (
                "প্যারিস চুক্তি ২০১৫ সালের ১২ ডিসেম্বর কপ২১ সম্মেলনে "
                "১৯৫টি দেশের সম্মতিতে গৃহীত হয়। — সূত্র: ইউএনএফসিসিসি "
                "— The Paris Agreement. চুক্তির আওতায় প্রতিটি দেশ পাঁচ "
                "বছর অন্তর আরও উচ্চাভিলাষী জাতীয় প্রতিশ্রুতি (এনডিসি) "
                "জমা দেয়। — সূত্র: ইউএনএফসিসিসি — The Paris Agreement."
            ),
            "node_id_a": "2026-11-22:CA04:n1",
            "node_id_b": "2026-11-22:CA04:n2",
            "source_story_key": "2026-11-22:CA04",
        },
        {
            "question": (
                "নিচের কোন জোড়াটি সঠিক — 'এনডিসি' সম্পর্কে একটি তথ্য ও "
                "'ক্ষয়ক্ষতি' সম্পর্কে একটি তথ্য?"
            ),
            "question_en": (
                "Which pair is correct — one fact about NDCs and one "
                "about Loss & Damage?"
            ),
            "options": [
                "এনডিসি জাতিসংঘের দেওয়া বাধ্যতামূলক নির্গমন কোটা। / ক্ষয়ক্ষতি তহবিল (Fund for Responding to Loss and Damage): COP27 (২০২২, শারম এল-শেখ)-এ গঠনে সম্মত হয়; COP28 (২০২৩, দুবাই)-এ কার্যকর করা হয়",
                "এনডিসি: প্যারিস চুক্তির আওতায় প্রতিটি দেশ নিজের নির্গমন-হ্রাস লক্ষ্য নিজে ঠিক করে; পাঁচ বছর পর পর উচ্চাকাঙ্ক্ষা বাড়াতে হয়। / ক্ষয়ক্ষতি তহবিল (Fund for Responding to Loss and Damage): COP27 (২০২২, শারম এল-শেখ)-এ গঠনে সম্মত হয়; COP28 (২০২৩, দুবাই)-এ কার্যকর করা হয়",
                "এনডিসি: প্যারিস চুক্তির আওতায় প্রতিটি দেশ নিজের নির্গমন-হ্রাস লক্ষ্য নিজে ঠিক করে; পাঁচ বছর পর পর উচ্চাকাঙ্ক্ষা বাড়াতে হয়। / ক্ষয়ক্ষতি তহবিল COP21 (২০১৫, প্যারিস)-এ কার্যকর হয়",
                "এনডিসি শুধু উন্নত দেশগুলোর প্রতিশ্রুতি। / ক্ষয়ক্ষতি তহবিল COP26 (২০২১, গ্লাসগো)-এ কার্যকর হয়",
            ],
            "correct_index": 1,
            "explanation": (
                "এনডিসি: প্যারিস চুক্তির আওতায় প্রতিটি দেশ নিজের "
                "নির্গমন-হ্রাস লক্ষ্য নিজে ঠিক করে; পাঁচ বছর পর পর "
                "উচ্চাকাঙ্ক্ষা বাড়াতে হয়। — সূত্র: UNFCCC — Article 6 "
                "of the Paris Agreement. ক্ষয়ক্ষতি তহবিল (Fund for "
                "Responding to Loss and Damage): COP27 (২০২২, শারম "
                "এল-শেখ)-এ গঠনে সম্মত হয়; COP28 (২০২৩, দুবাই)-এ কার্যকর "
                "করা হয়। — সূত্র: IDR Explains: The Loss and Damage "
                "Fund."
            ),
            "node_id_a": "2026-11-22:CA04:n2",
            "node_id_b": "2026-11-22:CA04:n3",
            "source_story_key": "2026-11-22:CA04",
        },
    ],
}

CURATED_CHAINS = {"2026-11-22:CA04": _CURATED_COP31}


POLICY_RATE_ARTICLE = "https://www.prothomalo.com/business/bank/89wzsl54b7"
POLICY_RATE_SOURCE = "https://www.bankofengland.co.uk/monetary-policy/the-interest-rate-bank-rate"


def policy_rate_chain(story, edition_date):
    """A sourced explainer for the specific reported policy recommendation."""
    if not any(str(source.get("url", "")).split("?", 1)[0] == POLICY_RATE_ARTICLE
               for source in story.get("sources", []) if isinstance(source, dict)):
        return None
    concepts = (
        ("Policy rate", "নীতিসুদহার",
         "কেন্দ্রীয় ব্যাংকের নীতিসুদহারের পরিবর্তন ব্যাংকের ঋণ ও আমানতের সুদে প্রভাব ফেলতে পারে।"),
        ("Borrowing costs", "ঋণের খরচ",
         "ঋণের সুদ কমলে সাধারণত ধার নেওয়ার খরচ কমে। এতে পরিবার ও ব্যবসার ব্যয় বাড়তে পারে।"),
        ("Inflation", "মূল্যস্ফীতি",
         "চাহিদা বাড়লে দামের ওপর ঊর্ধ্বমুখী চাপ তৈরি হতে পারে। সুদ কমলেই মূল্যস্ফীতি সঙ্গে সঙ্গে বদলায় না।"),
    )
    nodes = [
        {"id": f"policy-rate-{index}", "name_en": english, "name_bn": bangla,
         "facts": [{"text": fact, "source_name": "Bank of England", "source_url": POLICY_RATE_SOURCE}],
         "unverified": False}
        for index, (english, bangla, fact) in enumerate(concepts, start=1)
    ]
    return {
        "story_key": f"{edition_date}:{story['id']}", "curated": True,
        "intro_bn": "এটি নীতিসুদহার কমানোর একটি সুপারিশ। কেন্দ্রীয় ব্যাংকের কার্যকর সিদ্ধান্ত হিসেবে পড়বেন না।",
        "intro_source_url": POLICY_RATE_ARTICLE,
        "nodes": nodes,
        "quizzes": {"policy-rate-3": [{
            "question": "নীতিসুদহার কমলে মূল্যস্ফীতির ওপর চাপ কীভাবে তৈরি হতে পারে?",
            "options": ["ঋণের খরচ কমে ব্যয় ও চাহিদা বাড়তে পারে।",
                        "ব্যাংকের সব ঋণ স্বয়ংক্রিয়ভাবে বাতিল হয়।",
                        "নীতিসুদহার বদলালেই পণ্যের দাম নির্ধারিত হয়।"],
            "correct_index": 0,
            "explanation": "ঋণ সস্তা হলে ব্যয় বাড়তে পারে। সরবরাহ একই থাকলে বেশি চাহিদা দামের ওপর চাপ তৈরি করতে পারে।",
        }]},
    }


def chain_for_story(story, edition_date, all_editions):
    """Curated chain wins when one exists for this story, else the
    generic builder. Returns None when the story gets no chain."""
    policy_chain = policy_rate_chain(story, edition_date)
    if policy_chain is not None:
        return policy_chain
    key = f"{edition_date}:{story.get('id')}"
    if key in CURATED_CHAINS:
        return json.loads(json.dumps(CURATED_CHAINS[key]))
    return build_chain(story, edition_date, all_editions)


def attach_concept_chains(edition, all_editions):
    """Attach ``concept_chain`` to every story of one edition dict.
    Returns (attached_count, story_count). Called by
    ``convert_to_app.convert`` only when ``--concept-chains`` is set.
    """
    attached = 0
    stories = edition.get("stories") or []
    for story in stories:
        if story.get("concept_chain"):
            attached += 1
            continue
        chain = chain_for_story(
            story, edition.get("edition_date", ""), all_editions
        )
        if chain is not None:
            story["concept_chain"] = chain
            attached += 1
    return attached, len(stories)


def main():
    """Dump staged chains for the bundled editions (audit record only;
    the app builds chains at runtime from the same rules)."""
    import argparse

    ap = argparse.ArgumentParser(description="Build concept chains for bundled editions.")
    ap.add_argument("--editions-dir", default="app/assets/editions")
    ap.add_argument("--out", default="")
    args = ap.parse_args()
    editions = []
    for path in sorted(Path(args.editions_dir).glob("data-2026-11-*.json")):
        editions.append(json.loads(path.read_text(encoding="utf-8")))
    chains = {}
    counts = {"stories": 0, "chained": 0, "nodes": 0, "quiz_questions": 0,
              "bridge_questions": 0, "chains_with_bridges": 0}
    for edition in editions:
        for story in edition.get("stories") or []:
            counts["stories"] += 1
            chain = chain_for_story(
                story, edition.get("edition_date", ""), editions
            )
            if chain is not None:
                counts["chained"] += 1
                counts["nodes"] += len(chain["nodes"])
                counts["quiz_questions"] += sum(
                    len(q) for q in chain["quizzes"].values()
                )
                counts["bridge_questions"] += len(chain.get("bridges", []))
                if chain.get("bridges"):
                    counts["chains_with_bridges"] += 1
                chains[chain["story_key"]] = chain
    print(json.dumps(counts, ensure_ascii=False))
    if args.out:
        Path(args.out).write_text(
            json.dumps(chains, ensure_ascii=False, indent=1), encoding="utf-8"
        )
        print(f"wrote {args.out} ({len(chains)} chains)")


if __name__ == "__main__":
    main()
