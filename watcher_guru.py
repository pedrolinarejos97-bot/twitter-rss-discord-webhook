import json
import os
import re
from pathlib import Path
from urllib.parse import urlparse

import requests
from bs4 import BeautifulSoup

STATE = Path("watcher-guru-state.json")
FEED = "https://t.me/s/WatcherGuru"
SEPARATOR = "━━━━━━━━━━━━━━━━━━━━"


def fetch_posts():
    response = requests.get(FEED, timeout=30)
    response.raise_for_status()
    page = BeautifulSoup(response.text, "html.parser")
    posts = []
    for post in page.select(".tgme_widget_message[data-post]"):
        match = re.fullmatch(r"watcherguru/(\d+)", post["data-post"], re.I)
        if not match:
            continue
        text = post.select_one(".tgme_widget_message_text")
        if text:
            for link in text.select("a"):
                link.decompose()
            headline = text.get_text(" ", strip=True)
            headline = re.sub(r"\s*(?:📰\s*)?@WatcherGuru\s*$|\s*📰\s*$", "", headline, flags=re.I)
        else:
            headline = ""
        photos = []
        for element in post.select(".tgme_widget_message_photo_wrap"):
            match_url = re.search(r"url\(['\"]?(https://[^'\")]+)", element.get("style", ""))
            if match_url:
                url = match_url[1]
                if (urlparse(url).hostname or "").endswith(".telesco.pe"):
                    photos.append(url)
        posts.append((int(match[1]), headline, list(dict.fromkeys(photos))))
    if not posts:
        raise RuntimeError("No se pudieron leer publicaciones de Telegram.")
    return sorted(posts)


def translate(headline):
    prefix = re.match(r"^JUST IN\s*:?\s*", headline, re.I)
    body = headline[prefix.end():] if prefix else headline
    if not body:
        return "JUST IN:"
    response = requests.get(
        "https://api.mymemory.translated.net/get",
        params={"q": body, "langpair": "en|es"},
        timeout=30,
    )
    response.raise_for_status()
    result = response.json()
    translated = result.get("responseData", {}).get("translatedText", "")
    if result.get("responseStatus") != 200 or not translated.strip():
        raise RuntimeError("El servicio de traducción no devolvió un titular.")
    return f"JUST IN: {translated}" if prefix else translated


def publish(webhook, headline, photos):
    content = f"{headline}\n{SEPARATOR}" if headline else SEPARATOR
    payload = {"username": "Day Trading News", "content": content, "allowed_mentions": {"parse": []}}
    files = []
    for index, url in enumerate(photos[:10]):
        image = requests.get(url, timeout=30)
        image.raise_for_status()
        mime = image.headers.get("Content-Type", "").split(";")[0]
        extension = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}.get(mime)
        if not extension:
            raise RuntimeError("Telegram devolvió un formato de imagen inesperado.")
        files.append((f"files[{index}]", (f"imagen-{index + 1}.{extension}", image.content, mime)))
    try:
        if files:
            response = requests.post(webhook, data={"payload_json": json.dumps(payload)}, files=files, timeout=30)
        else:
            response = requests.post(webhook, json=payload, timeout=30)
    except requests.RequestException:
        raise RuntimeError("No se pudo conectar con Discord.") from None
    if not response.ok:
        raise RuntimeError(f"Discord devolvió HTTP {response.status_code}.")


def save_cursor(post_id):
    STATE.write_text(json.dumps({"last_post_id": post_id}) + "\n", encoding="utf-8")


def main():
    webhook = os.environ.get("WATCHER_GURU_WEBHOOK")
    if not webhook:
        raise RuntimeError("Falta el secreto WATCHER_GURU_WEBHOOK.")
    posts = fetch_posts()
    if not STATE.exists():
        save_cursor(posts[-1][0])
        return
    cursor = json.loads(STATE.read_text(encoding="utf-8"))["last_post_id"]
    for post_id, headline, photos in posts:
        if post_id <= cursor:
            continue
        if headline or photos:
            publish(webhook, translate(headline) if headline else "", photos)
            print(f"Discord accepted post {post_id} with {len(photos)} photos.", flush=True)
        save_cursor(post_id)


if __name__ == "__main__":
    main()
