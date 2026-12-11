# test_key.py
import time

from google import genai
from app.config import GEMINI_API_KEYS, GEMINI_MODEL, RETRY_MAX_ATTEMPTS, RETRY_INITIAL_WAIT


def test_keys() -> int:
    if not GEMINI_API_KEYS:
        print("ERROR: GEMINI_API_KEY is empty in .env file")
        return 1

    failed = 0
    for index, key in enumerate(GEMINI_API_KEYS, start=1):
        print(f"Testing API key #{index}/{len(GEMINI_API_KEYS)}")
        client = genai.Client(api_key=key)
        wait = RETRY_INITIAL_WAIT

        for attempt in range(1, RETRY_MAX_ATTEMPTS + 1):
            print(f"Attempt {attempt}/{RETRY_MAX_ATTEMPTS} — calling Gemini...")
            try:
                response = client.models.generate_content(
                    model=GEMINI_MODEL,
                    contents="Say hello in one word.",
                )
                print(f"Response : {response.text.strip()}")
                print("SUCCESS: API key is working correctly!")
                break
            except Exception as exc:
                err = str(exc).lower()
                print(f"Error    : {str(exc).replace(key, '[REDACTED]')}")
                retryable = any(k in err for k in [
                    "429", "500", "503", "504",
                    "quota", "rate", "unavailable",
                    "high demand", "try again",
                    "timeout", "internal",
                ])
                if retryable and attempt < RETRY_MAX_ATTEMPTS:
                    delay = max(35, wait)
                    print(f"Temporary error. Waiting {delay}s before retry...")
                    time.sleep(delay)
                    wait = min(wait * 2, 120)
                else:
                    print("Non-retryable error or max attempts reached.")
                    failed += 1
                    break
    return int(failed > 0)


if __name__ == "__main__":
    raise SystemExit(test_keys())
