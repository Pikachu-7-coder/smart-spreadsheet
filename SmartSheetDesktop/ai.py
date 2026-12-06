"""AI and web research helpers for SmartSheet Desktop. Standard library only."""

import hashlib
import html
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed

HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(HERE, "config.json")
CACHE_PATH = os.path.join(HERE, "cache.json")
_cfg_cache = None
_cfg_mtime = 0
_response_cache = None
DEFAULT_HEADERS = ["Category", "Item", "Field", "Value"]
DEFAULT_TASK = "Research each record, clean, categorize and summarize it. For 'best/top' requests give the commonly cited answer."
DEFAULT_CATEGORY_RULE = "Choose a short, specific category for each item."

SYSTEMATIC_RULES = (
    " One atomic data point per row: never merge several facts, bullets or a list into one cell. "
    "Use 'Item' for the subject name and 'Field' for the attribute name (e.g. Location, History, "
    "Architecture, Significance). 'Value' must be one detailed factual statement of 20 to 45 words "
    "with concrete names, dates, numbers and context — not a short fragment. Repeat Item and "
    "Category on every row. 'Category' must be a descriptive label of up to 6 words that combines "
    "the user's demanded criterion with the item type (e.g. 'China — Ancient Monument' or "
    "'Wildlife — African Mammal'); use different categories where the data requires it. Use "
    "consistent Title Case, keep input order, never leave a column empty ('Not available' only "
    "if truly unknown), no markdown or commentary."
)


def load_config():
    global _cfg_cache, _cfg_mtime
    try:
        mtime = os.path.getmtime(CONFIG_PATH)
    except Exception:
        mtime = 0
    if _cfg_cache is not None and mtime == _cfg_mtime:
        return dict(_cfg_cache)
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as handle:
            cfg = json.load(handle)
    except Exception:
        cfg = {}
    defaults = {
        "base_url": "https://api.groq.com/openai/v1",
        "api_key": "",
        "model": "openai/gpt-oss-120b",
        "search_provider": "duckduckgo",
        "search_api_key": "",
        "task": DEFAULT_TASK,
        "category_rule": DEFAULT_CATEGORY_RULE,
    }
    defaults.update(cfg if isinstance(cfg, dict) else {})
    defaults.setdefault("cache", True)
    _cfg_cache, _cfg_mtime = defaults, mtime
    return dict(defaults)


def save_config(cfg):
    global _cfg_cache, _cfg_mtime
    with open(CONFIG_PATH, "w", encoding="utf-8") as handle:
        json.dump(cfg, handle, indent=2, ensure_ascii=False)
    _cfg_cache = dict(cfg)
    try:
        _cfg_mtime = os.path.getmtime(CONFIG_PATH)
    except Exception:
        _cfg_mtime = 0


def load_cache():
    global _response_cache
    if _response_cache is None:
        try:
            with open(CACHE_PATH, "r", encoding="utf-8") as handle:
                _response_cache = json.load(handle)
        except Exception:
            _response_cache = {}
    return _response_cache


def save_cache():
    try:
        with open(CACHE_PATH, "w", encoding="utf-8") as handle:
            json.dump(load_cache(), handle, ensure_ascii=False)
    except Exception:
        pass


def clear_cache():
    global _response_cache
    _response_cache = {}
    save_cache()


def response_key(messages, cfg, max_tokens, json_mode):
    raw = json.dumps(
        [cfg.get("base_url"), cfg.get("model"), messages, max_tokens, json_mode],
        sort_keys=True, ensure_ascii=False,
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def http_json(url, method="GET", headers=None, body=None, timeout=60):
    headers = dict(headers or {})
    headers.setdefault("User-Agent", "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                                     "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36")
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers.setdefault("Content-Type", "application/json")
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8", "replace"))


def effective_key(cfg):
    key = str(cfg.get("api_key") or "").strip()
    if key:
        return key
    base = str(cfg.get("base_url") or "").lower()
    names = ["GROQ_API_KEY"] if "groq" in base else ["OPENAI_API_KEY"]
    names += ["OPENAI_API_KEY", "GROQ_API_KEY", "AI_API_KEY"]
    for name in names:
        value = os.environ.get(name)
        if value:
            return value
    return ""


def chat(messages, cfg, max_tokens=1400, json_mode=True):
    key = effective_key(cfg)
    if not key:
        raise RuntimeError("No AI API key. Set it in Settings > API key.")
    url = str(cfg.get("base_url") or "https://api.groq.com/openai/v1").rstrip("/") + "/chat/completions"
    payload = {
        "model": cfg.get("model") or "openai/gpt-oss-120b",
        "messages": messages,
        "temperature": 0.2,
        "max_tokens": max_tokens,
    }
    if json_mode:
        payload["response_format"] = {"type": "json_object"}
    cache_enabled = bool(cfg.get("cache", True))
    key_hash = response_key(messages, cfg, max_tokens, json_mode) if cache_enabled else ""
    if cache_enabled:
        cached = load_cache().get(key_hash)
        if cached:
            return cached
    headers = {"Authorization": "Bearer " + key}
    last = "AI request failed"
    for attempt in range(3):
        try:
            result = http_json(url, "POST", headers, payload, timeout=120)
            answer = result["choices"][0]["message"]["content"]
            if cache_enabled:
                load_cache()[key_hash] = answer
                save_cache()
            return answer
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:250]
            last = "HTTP %s: %s" % (exc.code, detail)
            if exc.code == 400 and json_mode:
                payload.pop("response_format", None)
                json_mode = False
                continue
            if exc.code in (429, 500, 502, 503) and attempt < 2:
                time.sleep(2 * (attempt + 1))
                continue
            break
        except Exception as exc:
            last = str(exc)
            if attempt < 2:
                time.sleep(2 * (attempt + 1))
                continue
    raise RuntimeError(last)


def answer_question(question, cfg, sources=None):
    system = (
        "You answer questions concisely for a spreadsheet cell. Plain text only, no markdown, "
        "no JSON. Under 150 words. If web results are given, use them and stay factual."
    )
    user = "Question: " + question[:1500]
    if sources is not None:
        user += "\n\nWEB RESULTS:\n" + format_sources(sources)
    return chat(
        [{"role": "system", "content": system}, {"role": "user", "content": user}],
        cfg, 900, False,
    )


def strip_tags(value):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", value or ""))).strip()


def search_duckduckgo(query):
    url = "https://html.duckduckgo.com/html/?q=" + urllib.parse.quote(query)
    request = urllib.request.Request(
        url,
        headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                              "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"},
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        page = response.read().decode("utf-8", "replace")
    pattern = (r'class="result__a"[^>]*href="([^"]+)"[^>]*>(.*?)</a>'
               r'.*?class="result__snippet"[^>]*>(.*?)</a>')
    results = []
    for match in re.finditer(pattern, page, re.S):
        href = html.unescape(match.group(1))
        if href.startswith("//"):
            href = "https:" + href
        target = urllib.parse.parse_qs(urllib.parse.urlparse(href).query).get("uddg", [href])[0]
        title, snippet = strip_tags(match.group(2)), strip_tags(match.group(3))
        bad = ("duckduckgo.com/y.js", "bing.com/aclick", "duckduckgo.com/l/")
        if title and target.startswith("http") and not any(part in target for part in bad):
            results.append({"title": title, "url": target, "snippet": snippet})
        if len(results) >= 5:
            break
    return results


def search_wikipedia(query):
    url = ("https://en.wikipedia.org/w/api.php?action=query&list=search&srsearch="
           + urllib.parse.quote(query) + "&format=json&srlimit=5")
    request = urllib.request.Request(
        url,
        headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                              "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"},
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        data = json.loads(response.read().decode("utf-8", "replace"))
    return [
        {
            "title": item.get("title", ""),
            "url": "https://en.wikipedia.org/wiki/"
                   + urllib.parse.quote(item.get("title", "").replace(" ", "_")),
            "snippet": strip_tags(item.get("snippet", "")),
        }
        for item in data.get("query", {}).get("search", [])
    ]


def web_search(query, cfg):
    provider = str(cfg.get("search_provider") or "duckduckgo").lower()
    key = str(cfg.get("search_api_key") or "").strip()
    try:
        if provider == "tavily":
            data = http_json("https://api.tavily.com/search", "POST",
                             {"Authorization": "Bearer " + key},
                             {"api_key": key, "query": query, "max_results": 5,
                              "search_depth": "basic", "include_answer": False}, 40)
            return [{"title": i.get("title", ""), "url": i.get("url", ""),
                     "snippet": i.get("content", "")} for i in data.get("results", [])]
        if provider == "brave":
            url = ("https://api.search.brave.com/res/v1/web/search?q="
                   + urllib.parse.quote(query) + "&count=5")
            data = http_json(url, "GET", {"X-Subscription-Token": key, "Accept": "application/json"},
                             None, 40)
            return [{"title": i.get("title", ""), "url": i.get("url", ""),
                     "snippet": i.get("description", "")}
                    for i in data.get("web", {}).get("results", [])]
        if provider == "serper":
            data = http_json("https://google.serper.dev/search", "POST", {"X-API-KEY": key},
                             {"q": query, "num": 5}, 40)
            return [{"title": i.get("title", ""), "url": i.get("link", ""),
                     "snippet": i.get("snippet", "")} for i in data.get("organic", [])]
        if provider == "wikipedia":
            return search_wikipedia(query)
        if provider == "duckduckgo":
            found = search_duckduckgo(query)
            return found if found else search_wikipedia(query)
    except Exception:
        return []
    return []


def format_sources(results):
    if not results:
        return "No web results. Use your own knowledge and say 'uncertain' when unsure."
    return "\n".join(
        "%d. %s\n   URL: %s\n   %s" % (i, item.get("title", ""), item.get("url", ""),
                                       item.get("snippet", ""))
        for i, item in enumerate(results, 1)
    )


def parse_json_object(text):
    if not text:
        return {}
    value = re.sub(r"\s*```$", "", re.sub(r"^```(?:json)?\s*", "", str(text).strip(), flags=re.I))
    start, end = value.find("{"), value.rfind("}")
    if start >= 0 and end > start:
        try:
            return json.loads(value[start:end + 1])
        except Exception:
            pass
    start, end = value.find("["), value.rfind("]")
    if start >= 0 and end > start:
        try:
            return {"_array": json.loads(value[start:end + 1])}
        except Exception:
            pass
    return {}


def ensure_category(headers):
    cleaned = []
    for header in headers:
        name = str(header).strip()
        if name and name.lower() not in [item.lower() for item in cleaned]:
            cleaned.append(name)
    if not any("categor" in item.lower() for item in cleaned):
        cleaned.insert(0, "Category")
    return cleaned[:12]


def build_search_query(record):
    return re.sub(r"^(person\s*[a-z]?\s+asks?\s*:\s*)", "", str(record).strip(), flags=re.I)[:200]


def with_rule(task, rule):
    base = str(task or "").strip()
    rule = str(rule or "").strip()
    if rule and rule.lower() not in base.lower():
        base = (base + "\n\nCategory rule demanded by user: " + rule).strip()
    return base or DEFAULT_TASK


def generate_headers(records, task, cfg, category_rule=""):
    sample = [str(r) for r in records if str(r).strip()][:15]
    if not sample:
        raise RuntimeError("No records found.")
    system = (
        "You design spreadsheet columns for records that may ask for a LIST of things. "
        "Return ONLY a JSON object: {\"headers\": [\"Category\", \"Item\", \"Key Points\", ...]}. "
        "Always include 'Category', a short item/name column, and a 'Key Points' column for "
        "bullet-point details. Add 1-3 context columns (location, year, type) when useful. "
        "Use these headers in this order: Category, Item, Field, Value, Source. "
        "Each row must hold one detailed atomic data point, not a list or several bullets."
        + SYSTEMATIC_RULES
    )
    user = ("Task: " + with_rule(task or cfg.get("task") or DEFAULT_TASK, category_rule)
            + "\n\nSample records:\n" + "\n".join("- " + s[:300] for s in sample))
    data = parse_json_object(chat(
        [{"role": "system", "content": system}, {"role": "user", "content": user}], cfg, 600))
    headers = data.get("headers") or data.get("_array") or []
    if not isinstance(headers, list):
        headers = []
    return ensure_category([str(item) for item in headers] or DEFAULT_HEADERS)


def research_record(record, headers, task, cfg, category_rule=""):
    sources = web_search(build_search_query(record), cfg)
    task = with_rule(task or cfg.get("task") or DEFAULT_TASK, category_rule)
    keys = ", ".join('"%s"' % header.replace('"', "") for header in headers)
    system = (
        "You are an AI research agent in a spreadsheet. Use WEB RESULTS when relevant, otherwise "
        "your own knowledge. If the record asks for a NUMBERED LIST of things (e.g. 7 monuments, "
        "10 animals, 10 car types), return a JSON ARRAY with ONE object PER ITEM, each object "
        "using exactly these keys: " + keys + ". Otherwise return a single JSON object with those "
        "keys. Every value must be a string. Make ONE object per atomic data point, never several "
        "facts in one cell; put a single short fact in the 'Value' column and its attribute name in "
        "'Field'. For the "
        "Category value, obey the user's Category rule exactly: if it names categories, use only "
        "those labels; if it says categorize by a field (country, type, era, etc.), use that field. "
        "Otherwise give a descriptive Category of up to 6 words including region and item type. "
        "For subjective 'best/top' "
        "requests give the commonly cited answer instead of refusing. Write 'uncertain' only for "
        "a specific fact you cannot verify, never for the whole row. No markdown, no code fences."
        + SYSTEMATIC_RULES
    )
    user = ("Task: " + (task or cfg.get("task") or DEFAULT_TASK) + "\n\nRecord:\n"
            + str(record)[:2000] + "\n\nWEB RESULTS:\n" + format_sources(sources))
    raw = chat([{"role": "system", "content": system}, {"role": "user", "content": user}],
               cfg, 4000)
    data = parse_json_object(raw)
    if "_array" in data and isinstance(data["_array"], list):
        items = [item for item in data["_array"] if isinstance(item, dict)]
    else:
        items = []
        for value in data.values():
            if isinstance(value, list) and value and all(isinstance(i, dict) for i in value):
                items = value
                break
        if not items:
            items = [data]
    rows = []
    for index, item in enumerate(items or [{}], 1):
        values = {}
        for header in headers:
            value = item.get(header, "uncertain")
            if isinstance(value, (dict, list)):
                value = json.dumps(value, ensure_ascii=False)
            values[header] = str(value).strip()
        label = str(values.get(headers[1], "")).strip() if len(items) > 1 and len(headers) > 1 else ""
        rows.append({
            "record": label or (str(record) if len(items) == 1 else "%s #%d" % (record, index)),
            "values": values,
            "sources": sources[:5],
        })
    return rows


def research_batch(records, headers, task, cfg, category_rule="", existing_rows=None):
    task = with_rule(task or cfg.get("task") or DEFAULT_TASK, category_rule)
    queries = []
    for record in records:
        query = build_search_query(record)
        if query and query not in queries:
            queries.append(query)
    searched = {}
    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = {pool.submit(web_search, query, cfg): query for query in queries}
        for future in as_completed(futures):
            searched[futures[future]] = future.result()

    blocks = []
    for index, record in enumerate(records):
        query = build_search_query(record)
        block = ("Record: " + str(record)[:1200]
                 + "\nWEB RESULTS:\n" + format_sources(searched.get(query, [])))
        known = existing_rows[index] if existing_rows and index < len(existing_rows) else None
        if known:
            pairs = ["%s=%s" % (key, str(value)[:180]) for key, value in known.items()
                     if str(value).strip()]
            if pairs:
                block += "\nKnown data already in sheet (keep these values): " + "; ".join(pairs)
        blocks.append(block)

    keys = ", ".join('"%s"' % header.replace('"', "") for header in headers)
    system = (
        "You are an AI research agent in a spreadsheet. Return ONLY a valid JSON ARRAY with "
        "ONE object per record, in the same order as given. Each object must have exactly "
        "these keys: \"Record\", " + keys + ". Every value must be a string. Put 2 to 4 short "
        "single fact per cell: put one short fact in 'Value' and its attribute name in 'Field'. "
        "For the "
        "Category value, obey the user's Category rule exactly: if it names categories, use "
        "only those labels; if it says categorize by a field, use that field. Otherwise use a "
        "descriptive category of up to 6 words that combines the demanded criterion with item "
        "type. Never dump a list or several facts into one "
        "cell: make ONE object per atomic data point, with a single short fact in 'Value' and its "
        "attribute name in 'Field'. If a record asks for N items with M facts each, make N*M rows. "
        "For subjective 'best/top' requests give the commonly cited answer. Treat any 'Known "
        "data already in sheet' as authoritative: keep those values unchanged and use them to "
        "fill the remaining columns. Write 'uncertain' only for a specific fact you cannot "
        "verify. No markdown, no code fences."
        + SYSTEMATIC_RULES
    )
    user = "Task: " + task + "\n\n" + "\n\n".join(blocks)
    raw = chat([{"role": "system", "content": system}, {"role": "user", "content": user}],
               cfg, 8000, True)
    data = parse_json_object(raw)
    items = data.get("_array") or []
    if not items:
        for value in data.values():
            if isinstance(value, list) and value and all(isinstance(i, dict) for i in value):
                items = value
                break
    if not items:
        raise RuntimeError("Batch AI returned no usable rows")

    rows = []
    for index, item in enumerate(items):
        values = {}
        for header in headers:
            value = item.get(header, "uncertain")
            if isinstance(value, (dict, list)):
                value = json.dumps(value, ensure_ascii=False)
            values[header] = str(value).strip()
        name_key = headers[1] if len(headers) > 1 else None
        name = str(item.get(name_key, "")).strip() if name_key else ""
        label = str(item.get("Record", "")).strip() or name
        if not label:
            label = records[index] if index < len(records) else "Item %d" % (index + 1)
        rows.append({
            "record": label,
            "values": values,
            "sources": searched.get(build_search_query(records[index]), [])[:5]
            if index < len(records) else [],
        })
    return rows


def describe_categories(results, headers, cfg):
    category_header = next((h for h in headers if "categor" in h.lower()), "Category")
    names, counts, samples = [], {}, {}
    for row in results:
        name = str((row.get("values") or {}).get(category_header, "")).strip() or "Uncategorized"
        if name not in counts:
            names.append(name)
            counts[name] = 0
            samples[name] = []
        counts[name] += 1
        values = row.get("values") or {}
        summary = str(values.get("Value") or values.get("Summary") or row.get("record", ""))
        if summary and len(samples[name]) < 4:
            samples[name].append(summary[:160])
    if not names:
        return []
    system = ("You write short category descriptions. Return ONLY JSON: "
              "{\"categories\": [{\"name\": \"...\", \"details\": \"...\"}]}. "
              "Details under 25 words, plain text, no markdown.")
    user = "\n".join("- %s | examples: %s" % (n, "; ".join(samples[n])) for n in names)
    try:
        data = parse_json_object(chat(
            [{"role": "system", "content": system}, {"role": "user", "content": user}], cfg, 800))
        described = {}
        for entry in data.get("categories", []) or []:
            if isinstance(entry, dict):
                described[str(entry.get("name", "")).strip().lower()] = str(entry.get("details", "")).strip()
        return [{"name": n, "details": described.get(n.lower()) or "%d result(s)" % counts[n],
                 "count": counts[n]} for n in names]
    except Exception:
        return [{"name": n, "details": "%d result(s)" % counts[n], "count": counts[n]} for n in names]
