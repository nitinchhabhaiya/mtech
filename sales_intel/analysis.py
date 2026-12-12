"""LLM analysis with a deterministic, evidence-based qualification gate."""
from __future__ import annotations

import json
import os
import re
import ssl
import urllib.error
import urllib.request
import certifi


def _normalize(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip().casefold()


def _nonempty(data: dict, key: str, limit: int = 900) -> str:
    value = data.get(key)
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError(f"LLM returned an invalid {key}")
    return value.strip()


def analyze(research: dict) -> dict:
    endpoint = os.getenv("LLM_API_URL", "https://api.openai.com/v1/chat/completions")
    model = os.getenv("LLM_MODEL", "").strip()
    key = os.getenv("LLM_API_KEY", "").strip()
    if not model:
        raise ValueError("Set LLM_MODEL before running analysis")
    extracts = []
    for page in research["pages"]:
        extracts.append(f"SOURCE: {page['url']}\nTITLE: {page['title']}\nTEXT:\n{page['text'][:9000]}")
    system = (
        "You produce concise sales research from the supplied website text only. "
        "Return one JSON object and no markdown. Required keys: overview, product_service, "
        "target_customer, b2b_decision, b2b_reason, b2b_evidence, sales_questions. "
        "All values are strings except sales_questions, an array of exactly three distinct strings. "
        "b2b_decision must be Yes or No. Use Yes only when the website explicitly describes "
        "selling products or services to businesses, organizations, or commercial clients. "
        "For Yes, b2b_evidence must be an exact contiguous quote from supplied TEXT demonstrating this; "
        "otherwise choose No and set b2b_evidence to an empty string. "
        "No can mean either consumer-focused or insufficient evidence; explain which in b2b_reason. "
        "Do not infer business customers from generic words such as services or solutions. "
        "If a detail is missing, say 'Not stated on the reviewed pages'. "
        "Make questions specific to the observed company and end each with a question mark."
    )
    payload = {"model": model, "messages": [
        {"role": "system", "content": system},
        {"role": "user", "content": f"LEAD: {research['lead']}\n\n" + "\n\n".join(extracts)}
    ]}
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = "Bearer " + key
    request = urllib.request.Request(endpoint, data=json.dumps(payload).encode(), headers=headers, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=60, context=ssl.create_default_context(cafile=certifi.where())) as response:
            raw = response.read(500_001)
    except urllib.error.HTTPError as exc:
        detail = exc.read(1000).decode(errors="replace")
        raise ValueError(f"LLM service returned HTTP {exc.code}: {detail}") from exc
    except urllib.error.URLError as exc:
        raise ValueError(f"LLM service unavailable: {exc.reason}") from exc
    if len(raw) > 500_000:
        raise ValueError("LLM response is too large")
    try:
        reply = json.loads(raw)
        content = reply["choices"][0]["message"]["content"]
        data = json.loads(content)
    except (KeyError, IndexError, TypeError, json.JSONDecodeError) as exc:
        raise ValueError("LLM response was not valid JSON in chat completions format") from exc
    if not isinstance(data, dict):
        raise ValueError("LLM result must be a JSON object")
    result = {key: _nonempty(data, key) for key in ("overview", "product_service", "target_customer", "b2b_reason")}
    decision = data.get("b2b_decision")
    if decision not in {"Yes", "No"}:
        raise ValueError("LLM qualification must be exactly Yes or No")
    evidence = data.get("b2b_evidence")
    if not isinstance(evidence, str) or len(evidence) > 500:
        raise ValueError("LLM returned invalid B2B evidence")
    if decision == "Yes":
        if len(evidence.strip()) < 15 or not any(_normalize(evidence) in _normalize(p["text"]) for p in research["pages"]):
            raise ValueError("LLM claimed B2B qualification without a verifiable website quote")
    questions = data.get("sales_questions")
    if not isinstance(questions, list) or len(questions) != 3 or any(not isinstance(q, str) or len(q.strip()) < 12 or len(q) > 300 or not q.strip().endswith("?") for q in questions):
        raise ValueError("LLM must return exactly three usable sales questions")
    if len({_normalize(q) for q in questions}) != 3:
        raise ValueError("LLM returned duplicate sales questions")
    result.update({"b2b_decision": decision, "b2b_evidence": evidence.strip(), "sales_questions": [q.strip() for q in questions], "source_urls": [p["url"] for p in research["pages"]]})
    return result
