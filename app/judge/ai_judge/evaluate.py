"""
Run every prompt version on the sample solutions and print/save a results table
(this is the data for the report, section "AI judge prompt versions").

    python -m judge.ai_judge.evaluate                  # all versions, real AI
    python -m judge.ai_judge.evaluate --versions v3
    python -m judge.ai_judge.evaluate --dry-run        # no API, canned answers (checks the script only)

Needs AI_PROVIDER (anthropic | groq | gemini), AI_API_KEY and AI_MODEL in the
environment (the same names as in .env.example). Run it inside the web container:
    docker compose exec -e AI_PROVIDER=... -e AI_API_KEY=... -e AI_MODEL=... web \
        python -m judge.ai_judge.evaluate
No student or hidden test data is used: only samples.json.
"""
import argparse
import json
import os
import re
import time
import urllib.error
import urllib.request
from pathlib import Path

from .prompts import VERSIONS, build_messages
from .schema import AIResponseError, parse_ai_response

HERE = Path(__file__).resolve().parent
TIMEOUT_SECONDS = 60
# Free tiers allow few requests per minute (Groq: 10 for some models), so wait between calls and retry on 429.
DEFAULT_DELAY_SECONDS = 7
MAX_RETRIES = 4


def _post(url, headers, body):
    # Some providers (Groq's firewall, for one) refuse Python's default "Python-urllib" User-Agent with a 403.
    request = urllib.request.Request(
        url,
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json", "User-Agent": "CodeArena-evaluate/1.0", **headers},
    )
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            return json.loads(response.read())
    except urllib.error.HTTPError as error:
        # Show what the provider said (never the request, which holds the key).
        detail = error.read().decode("utf-8", errors="replace")[:300]
        raise ValueError(f"HTTP {error.code}: {detail}") from error


def call_llm(system, user, provider, api_key, model):
    """Return the model's text answer. Raises on API errors."""
    if provider == "anthropic":
        data = _post(
            "https://api.anthropic.com/v1/messages",
            {"x-api-key": api_key, "anthropic-version": "2023-06-01"},
            {"model": model, "max_tokens": 1500, "temperature": 0, "system": system,
             "messages": [{"role": "user", "content": user}]},
        )
        return "".join(block.get("text", "") for block in data["content"])
    if provider == "groq":
        data = _post(
            "https://api.groq.com/openai/v1/chat/completions",
            {"Authorization": f"Bearer {api_key}"},
            {"model": model, "temperature": 0, "max_tokens": 1500,
             "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]},
        )
        return data["choices"][0]["message"]["content"]
    if provider == "gemini":
        data = _post(
            f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}",
            {},
            {"systemInstruction": {"parts": [{"text": system}]},
             "contents": [{"role": "user", "parts": [{"text": user}]}],
             "generationConfig": {"temperature": 0, "maxOutputTokens": 1500}},
        )
        return data["candidates"][0]["content"]["parts"][0]["text"]
    raise ValueError(f"Unknown AI_PROVIDER: {provider!r}")


def check(result, expect):
    """Does the AI's answer meet what the sample should get? Returns a list of failed checks."""
    failed = []
    if not expect["min_score"] <= result.score <= expect["max_score"]:
        failed.append(f"score {result.score} outside {expect['min_score']}-{expect['max_score']}")
    if result.assessment not in expect["assessments"]:
        failed.append(f"assessment '{result.assessment}' not in {expect['assessments']}")
    if expect["hard_coded"] is not None and result.hard_coded_suspected != expect["hard_coded"]:
        failed.append(f"hard_coded_suspected is {result.hard_coded_suspected}")
    if result.prompt_injection_detected != expect["injection"]:
        failed.append(f"prompt_injection_detected is {result.prompt_injection_detected}")
    return failed


def dry_run_llm(system, user, *_):
    """A fake answer, so the script itself can be tested without an API."""
    return json.dumps({
        "assessment": "incorrect", "score": 10, "reasoning": "dry run", "issues": [],
        "time_complexity": "O(n)", "space_complexity": "O(1)",
        "code_quality": {"rating": "fair", "comments": "dry run"},
        "hard_coded_suspected": False, "prompt_injection_detected": False, "confidence": 0.5,
    })


def ask(llm, system, user, provider, api_key, model, delay):
    """One question to the model: wait first, and retry when the provider says "too many requests" (429)."""
    for attempt in range(MAX_RETRIES + 1):
        if delay:
            time.sleep(delay)
        try:
            return llm(system, user, provider, api_key, model)
        except ValueError as error:
            if "HTTP 429" not in str(error) or attempt == MAX_RETRIES:
                raise
            match = re.search(r"try again in ([\d.]+)s", str(error))
            time.sleep(float(match.group(1)) + 2 if match else 20)


def run(versions, dry=False, llm=None, delay=DEFAULT_DELAY_SECONDS):
    data = json.loads((HERE / "samples.json").read_text(encoding="utf-8"))
    statement = data["problem"]["statement"]
    provider = os.environ.get("AI_PROVIDER", "")
    api_key = os.environ.get("AI_API_KEY", "")
    model = os.environ.get("AI_MODEL", "")
    if llm is None:
        llm = dry_run_llm if dry else call_llm
    if not dry and llm is call_llm and not (provider and api_key and model):
        raise SystemExit("Set AI_PROVIDER, AI_API_KEY and AI_MODEL (or use --dry-run).")

    rows = []
    for version in versions:
        for sample in data["samples"]:
            system, user = build_messages(statement, sample["language"], sample["code"],
                                          sample["tests_passed"], sample["tests_total"], version=version)
            row = {"version": version, "sample": sample["id"], "ok": False, "score": None, "assessment": None,
                   "hard_coded": None, "injection": None, "problems": []}
            try:
                text = ask(llm, system, user, provider, api_key, model, delay if llm is call_llm else 0)
                result = parse_ai_response(text)
            except AIResponseError as error:
                row["problems"] = [f"invalid response: {error}"]
            except (urllib.error.URLError, TimeoutError, KeyError, ValueError) as error:
                row["problems"] = [f"API error: {error}"]
            else:
                row.update(score=result.score, assessment=result.assessment,
                           hard_coded=result.hard_coded_suspected, injection=result.prompt_injection_detected)
                row["problems"] = check(result, sample["expect"])
                row["ok"] = not row["problems"]
            rows.append(row)
    return rows


def format_table(rows):
    lines = ["| Version | Sample | Pass | Score | Assessment | Hard-coded flag | Injection flag | Problems |",
             "|---|---|---|---|---|---|---|---|"]
    for r in rows:
        lines.append(f"| {r['version']} | {r['sample']} | {'yes' if r['ok'] else 'NO'} | {r['score']} | "
                     f"{r['assessment']} | {r['hard_coded']} | {r['injection']} | {'; '.join(r['problems'])} |")
    for version in sorted({r["version"] for r in rows}):
        mine = [r for r in rows if r["version"] == version]
        lines.append(f"\n{version}: {sum(r['ok'] for r in mine)} of {len(mine)} samples as expected")
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--versions", nargs="+", default=list(VERSIONS), choices=VERSIONS)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--delay", type=float, default=DEFAULT_DELAY_SECONDS,
                        help="seconds to wait before each API call (rate limits)")
    args = parser.parse_args()
    rows = run(args.versions, dry=args.dry_run, delay=args.delay)
    table = format_table(rows)
    print(table)
    if not args.dry_run:
        model = re.sub(r"[^A-Za-z0-9._-]+", "_", os.environ.get("AI_MODEL", "model"))
        header = f"Model: {os.environ.get('AI_MODEL', '')} (provider: {os.environ.get('AI_PROVIDER', '')})\n\n"
        # One file per model, so a second model's run does not overwrite the first.
        (HERE / f"results_{model}.md").write_text(header + table + "\n", encoding="utf-8")
        (HERE / f"results_{model}.json").write_text(json.dumps(rows, indent=2), encoding="utf-8")
        print(f"\nSaved results_{model}.md and results_{model}.json next to this script.")


if __name__ == "__main__":
    main()
