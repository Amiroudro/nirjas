"""Validation for the final Bangla story and current-affairs quiz."""

import re

_BANGLA_LETTER = re.compile(r"[\u0985-\u09b9]")
_LATIN_LETTER = re.compile(r"[A-Za-z]")
_BENGALI_STORY_FIELDS = ("headline", "one_liner", "summary", "why_it_matters")
_PERCENTAGE_POINTS = re.compile(r"_{2,}\s+percentage points?\b", re.IGNORECASE)
_PERCENT_UNIT = re.compile(r"\bpercent\b|%", re.IGNORECASE)


def _has_bangla(value):
    if not isinstance(value, str):
        return False
    bangla = len(_BANGLA_LETTER.findall(value))
    return bangla > 0 and bangla >= len(_LATIN_LETTER.findall(value))


def edition_problems(english, bangla):
    if not isinstance(english, dict) or not isinstance(bangla, dict):
        return ["English edition and Bangla overlay are required"]
    stories = bangla.get("stories")
    questions = bangla.get("mcqs")
    if not isinstance(stories, dict) or not isinstance(questions, dict):
        return ["Bangla stories and questions must be keyed by their edition IDs"]
    english_stories = english.get("stories")
    english_questions = english.get("mcqs")
    if not isinstance(english_stories, list) or not isinstance(english_questions, list):
        return ["Edition stories and questions must be lists"]
    problems = []
    for source in english_stories:
        if not isinstance(source, dict) or not isinstance(source.get("id"), str):
            problems.append("A story is missing its ID")
            continue
        identifier = source["id"]
        record = stories.get(identifier)
        for field in _BENGALI_STORY_FIELDS:
            if not isinstance(record, dict) or not _has_bangla(record.get(field)):
                problems.append(f"{identifier}: needs Bangla {field}")
        if source.get("category") == "Editorial & Opinion" and isinstance(record, dict):
            qa = record.get("exam_qa")
            argument = qa[0].get("a") if isinstance(qa, list) and qa and isinstance(qa[0], dict) else None
            if (not _has_bangla(argument) or argument.strip() == str(record.get("headline", "")).strip()):
                problems.append(f"{identifier}: needs a Bangla explanation of the editorial argument")
    for question in english_questions:
        if not isinstance(question, dict) or type(question.get("no")) is not int:
            problems.append("A question is missing its number")
            continue
        if question.get("section") != "Current Affairs":
            continue
        identifier = str(question["no"])
        translated = questions.get(identifier)
        for field in ("question", "explanation"):
            if not isinstance(translated, dict) or not _has_bangla(translated.get(field)):
                problems.append(f"MCQ {identifier}: needs Bangla {field}")
        options = question.get("options")
        key = question.get("correct")
        correct = options.get(key) if isinstance(options, dict) and isinstance(key, str) else None
        stem = question.get("question")
        if not isinstance(correct, str) or not isinstance(stem, str):
            problems.append(f"MCQ {identifier}: needs a question and correct answer")
        elif _PERCENTAGE_POINTS.search(stem) and _PERCENT_UNIT.search(correct):
            problems.append(f"MCQ {identifier}: percent answer used for percentage points")
    return problems


def apply_bangla_review(english, overlay, reviewed):
    """Apply localized text only to the exact story source or English question."""
    stories = {story["id"]: story for story in english["stories"]}
    for identifier, row in reviewed.get("stories", {}).items():
        story = stories.get(identifier)
        if story is None or not row.get("source_url") or row["source_url"] not in {
            source.get("url") for source in story.get("sources", [])
        }:
            raise ValueError(f"{identifier}: Bangla review refers to a different story")
        for field in _BENGALI_STORY_FIELDS:
            if field in row:
                if not _has_bangla(row[field]):
                    raise ValueError(f"{identifier}: reviewed {field} needs Bangla")
                overlay["stories"][identifier][field] = row[field]
        if "editorial_argument" in row:
            argument = row["editorial_argument"]
            if story.get("category") != "Editorial & Opinion" or not _has_bangla(argument):
                raise ValueError(f"{identifier}: invalid reviewed editorial argument")
            overlay["stories"][identifier]["exam_qa"][0]["a"] = argument
    questions = {str(question["no"]): question for question in english["mcqs"]}
    for identifier, row in reviewed.get("mcqs", {}).items():
        original = questions.get(identifier)
        if original is None or row.get("question_en") != original.get("question"):
            raise ValueError(f"MCQ {identifier}: Bangla review refers to a different question")
        for field in ("question", "explanation"):
            if field in row:
                if not _has_bangla(row[field]):
                    raise ValueError(f"MCQ {identifier}: reviewed {field} needs Bangla")
                overlay["mcqs"][identifier][field] = row[field]
        if "options" in row:
            options = row["options"]
            if not isinstance(options, dict) or set(options) != set("ABCD") or any(
                not isinstance(option, str) or not option.strip() for option in options.values()
            ):
                raise ValueError(f"MCQ {identifier}: reviewed options must contain four choices")
            overlay["mcqs"][identifier]["options"] = options
