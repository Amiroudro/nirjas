"""Curated, source-linked context for supported study stories."""

import re

from concept_chains import POLICY_RATE_ARTICLE, POLICY_RATE_SOURCE

PARIS_SOURCE = "https://unfccc.int/process-and-meetings/the-paris-agreement"
ADB_EDUCATION_ARTICLE = (
    "https://www.tbsnews.net/bangladesh/education/"
    "adb-approves-350-million-financing-package-modernise-education-bangladesh"
)
ADB_EDUCATION_SOURCE = (
    "https://www.adb.org/news/adb-approves-350-million-financial-package-"
    "advance-modern-education-bangladesh"
)


def _attach_adb_education(story):
    records = (
        ("finance", "উন্নয়ন অর্থায়ন", "৩৫০ মিলিয়ন ডলারের প্যাকেজে ৩০০ মিলিয়ন ডলার ফলাফলভিত্তিক ঋণ ও ৫০ মিলিয়ন ডলার অনুদান রয়েছে।"),
        ("programme", "নেক্সটজেন শিক্ষা কর্মসূচি", "এই অর্থায়ন বাংলাদেশের প্রাক্‌-প্রাথমিক, প্রাথমিক ও মাধ্যমিক শিক্ষার কর্মসূচিতে সহায়তা করবে।"),
        ("access", "শিক্ষার সুযোগ", "কর্মসূচির লক্ষ্য ২ কোটি ১০ লাখের বেশি শিক্ষার্থীর জন্য অন্তর্ভুক্তিমূলক শিক্ষার সুযোগ বাড়ানো।"),
    )
    source = ADB_EDUCATION_SOURCE
    publisher = "এশীয় উন্নয়ন ব্যাংক"
    story["knowledge_map"] = {
        "nodes": [_node(key, label, text, source, publisher) for key, label, text in records],
        "edges": [
            {"from": "finance", "to": "programme", "label_bn": "কর্মসূচিতে অর্থায়ন করে", "source_url": source},
            {"from": "programme", "to": "access", "label_bn": "শিক্ষার সুযোগ বাড়ানোর লক্ষ্য রাখে", "source_url": source},
        ],
    }
    story["concept_chain"] = {
        "intro_bn": "ঋণ ও অনুদান কীভাবে একটি জাতীয় শিক্ষা কর্মসূচিতে যুক্ত হয়, তা এই অর্থায়ন দিয়ে বোঝা যায়।",
        "intro_source_url": source,
        "nodes": [
            {"id": key, "name_bn": label, "unverified": False,
             "facts": [{"text": text, "source_url": source, "source_name": publisher}]}
            for key, label, text in records
        ],
    }


def _node(identifier, name, text, source_url, source_name):
    return {"id": identifier, "label_bn": name, "detail_bn": text,
            "source_url": source_url, "source_name": source_name}


def attach_study_context(stories, edition_date):
    for story in stories:
        urls = {str(source.get("url", "")).split("?", 1)[0]
                for source in story.get("sources", []) if isinstance(source, dict)}
        if ADB_EDUCATION_ARTICLE in urls:
            _attach_adb_education(story)
        if POLICY_RATE_ARTICLE in urls:
            story["knowledge_map"] = {
                "nodes": [
                    _node("rate", "নীতিসুদহার", "কেন্দ্রীয় ব্যাংকের নির্ধারিত সুদের হার ব্যাংকের ঋণ ও আমানতের সুদকে প্রভাবিত করতে পারে।",
                          POLICY_RATE_SOURCE, "Bank of England"),
                    _node("credit", "ঋণের খরচ", "ঋণের সুদ কমলে ধার নেওয়া সস্তা হতে পারে।",
                          POLICY_RATE_SOURCE, "Bank of England"),
                    _node("demand", "চাহিদা", "ধার নেওয়া সস্তা হলে পরিবার ও ব্যবসা ব্যয় বাড়াতে পারে।",
                          POLICY_RATE_SOURCE, "Bank of England"),
                    _node("prices", "মূল্যস্ফীতি", "চাহিদা বাড়লে দামের ওপর ঊর্ধ্বমুখী চাপ তৈরি হতে পারে।",
                          POLICY_RATE_SOURCE, "Bank of England"),
                ],
                "edges": [
                    {"from": "rate", "to": "credit", "label_bn": "ব্যাংকের সুদে প্রভাব ফেলে", "source_url": POLICY_RATE_SOURCE},
                    {"from": "credit", "to": "demand", "label_bn": "ধার ও ব্যয়ের সিদ্ধান্তে প্রভাব ফেলে", "source_url": POLICY_RATE_SOURCE},
                    {"from": "demand", "to": "prices", "label_bn": "দামের ওপর চাপ তৈরি করতে পারে", "source_url": POLICY_RATE_SOURCE},
                ],
            }
        # These are treaty milestones. They are background to the news,
        # rather than inferred dates about the current article.
        headline = story.get("headline") or ""
        if not re.search(r"\b(?:COP31|Paris Agreement)\b|কপ\s*[৩3][১1]|প্যারিস চুক্তি",
                         headline, re.IGNORECASE):
            continue
        milestones = (
            ("2015-12-12", "প্যারিস চুক্তি গৃহীত হয়", "কপ২১-এ গৃহীত চুক্তিটি আন্তর্জাতিক জলবায়ু সহযোগিতার কাঠামো নির্ধারণ করে।"),
            ("2016-11-04", "প্যারিস চুক্তি কার্যকর হয়", "গৃহীত হওয়ার দিন ও কার্যকর হওয়ার দিন আলাদা।"),
        )
        timeline = [
            {"date": day, "title_bn": title, "why_bn": why, "category": "background",
             "source_name": "UNFCCC", "source_url": PARIS_SOURCE}
            for day, title, why in milestones if day <= edition_date
        ]
        if len(timeline) > 1:
            story["timeline"] = timeline
