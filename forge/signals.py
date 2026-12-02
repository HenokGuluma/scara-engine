"""Fetch today's fresh headlines — the 'right time' context for generators."""
import random
import re
import xml.etree.ElementTree as ET

from core import net


def _items(xml_text, limit=25):
    root = ET.fromstring(xml_text.encode() if isinstance(xml_text, str) else xml_text)
    out = []
    for it in root.iter():
        if it.tag.split("}")[-1] not in ("item", "entry"):
            continue
        title = next((c.text for c in it if c.tag.split("}")[-1] == "title"), "") or ""
        desc = next((c.text for c in it if c.tag.split("}")[-1] in ("description", "summary")), "") or ""
        desc = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", desc)).strip()
        if title.strip():
            out.append(f"{title.strip()} — {desc[:160]}")
        if len(out) >= limit:
            break
    return out


def fetch(feeds):
    signals, errors = [], []
    for f in feeds:
        try:
            for line in _items(net.get(f["url"], timeout=20, tries=2).text):
                signals.append(f"[{f['name']}] {line}")
        except Exception as e:  # noqa: BLE001
            errors.append(f"{f['name']}: {type(e).__name__}")
    random.shuffle(signals)
    return signals, errors


def winlab_evidence(days=14):
    """Read-only: recent Win Lab hypotheses and patterns, as extra 'signals'.

    Opens a private copy of state/winlab.db.enc; if it doesn't exist or can't be
    decrypted, returns nothing — the Forge simply runs as before.
    """
    import json
    import sqlite3
    import tempfile
    import time
    from pathlib import Path

    from core import store
    enc = Path(__file__).resolve().parent.parent / "state" / "winlab.db.enc"
    f = store._fernet()
    if not enc.exists() or not f:
        return []
    try:
        with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as tmp:
            tmp.write(f.decrypt(enc.read_bytes()))
        con = sqlite3.connect(tmp.name)
        since = time.time() - days * 86400
        out = []
        for (data,) in con.execute("SELECT data FROM hypotheses WHERE ts>=? ORDER BY ts DESC LIMIT 3", (since,)):
            for h in json.loads(data):
                out.append(f"[Observed in real big wins] {h.get('title')}: {h.get('pattern_plain')} "
                           f"(mechanism: {h.get('mechanism')})")
        for (title,) in con.execute("SELECT title FROM patterns WHERE ts>=? ORDER BY strength DESC LIMIT 8", (since,)):
            out.append(f"[Tested big-win pattern] {title}")
        con.close()
        Path(tmp.name).unlink(missing_ok=True)
        return list(dict.fromkeys(out))
    except Exception:  # noqa: BLE001
        return []
