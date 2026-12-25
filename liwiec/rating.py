"""Deal ratings for the email, computed by the site's own code (site/rating.js) so the two always agree."""
import json
import subprocess
from datetime import date
from pathlib import Path

SCRIPT = Path(__file__).with_name("rate.mjs")


def rate_listings(history: dict[str, dict], today: str | None = None) -> dict[str, dict] | None:
    """{id: {level, pct, label}} for the active listings, or None if rating failed."""
    try:
        out = subprocess.run(
            ["node", str(SCRIPT), today or date.today().isoformat()],
            input=json.dumps(list(history.values())), capture_output=True,
            encoding="utf-8", timeout=60, check=True).stdout
        return json.loads(out)
    except (OSError, subprocess.SubprocessError, ValueError) as e:
        print(f"Rating error: {type(e).__name__}: {e}\n{getattr(e, 'stderr', None) or ''}")
        return None
