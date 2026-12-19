"""Builds the pages search engines and AI assistants read.

Run this after you publish or edit a journal entry:

    python build-search-pages.py

It reads the published entries from the site's database (the same public read
the homepage does) and writes:

    journal/<entry>.html   one plain, fast page per entry, with its own title and description
    journal/index.html     the list of every entry
    sitemap.xml            every page on the site
    feed.xml               an RSS feed of the journal
    llms.txt               a short guide to the site for AI assistants
    media/*.webp           a small copy of each photo used in an entry (needs Pillow: pip install pillow)
    media-map.js           tells the site which small copy stands in for which uploaded photo

Then upload the changed files with the rest of the site.
"""
import html, io, json, os, re, sys, urllib.request
from datetime import date, datetime, timezone
from email.utils import format_datetime

HERE = os.path.dirname(os.path.abspath(__file__))
SITE = "https://shumiile.com"
AUTHOR = "Shumiile J. Chishty"
GENRES = {"episode": "Weekly episode", "medicine": "Medicine", "travel": "Travel", "business": "Business", "reviews": "Reviews",
          "languages": "Languages", "fragrance": "Fragrance", "videography": "Film", "unique": "One-offs", "magic": "Magic"}
ICON = ('<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns=\'http://www.w3.org/2000/svg\' viewBox=\'0 0 64 64\'%3E%3Crect width=\'64\' height=\'64\' fill=\'%23030506\'/%3E'
        '%3Ccircle cx=\'32\' cy=\'32\' r=\'23\' fill=\'none\' stroke=\'%23cc7440\' stroke-width=\'5\'/%3E%3Cpath d=\'M27 18h10v9h9v10h-9v9H27v-9h-9V27h9z\' fill=\'%23e3a91f\'/%3E%3C/svg%3E">')
FONTS = ('<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>'
         '<link href="https://fonts.googleapis.com/css2?family=Big+Shoulders+Display:wght@700;900&family=IBM+Plex+Mono:wght@400;500&family=Manrope:wght@400;600&display=swap" rel="stylesheet">')
CSP = ('<meta http-equiv="Content-Security-Policy" content="default-src \'self\'; script-src \'self\' \'unsafe-inline\'; '
       'style-src \'self\' \'unsafe-inline\' https://fonts.googleapis.com; font-src https://fonts.gstatic.com; img-src \'self\' data: https:; '
       'media-src \'self\'; connect-src \'self\'; frame-src \'none\'; object-src \'none\'; base-uri \'self\'; form-action \'self\'">'
       '<meta name="referrer" content="strict-origin-when-cross-origin">')
LITE = {}
esc = lambda s: html.escape(str(s or ""), quote=True)


def read(name):
    return io.open(os.path.join(HERE, name), encoding="utf-8").read()


def write(name, text):
    path = os.path.join(HERE, name)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    io.open(path, "w", encoding="utf-8", newline="\n").write(text)


def fetch_posts():
    src = read("index.html")
    url = re.search(r'const SB_URL\s*=\s*"([^"]+)"', src).group(1)
    key = re.search(r'const SB_KEY\s*=\s*"([^"]+)"', src).group(1)
    req = urllib.request.Request(url + "/rest/v1/posts?select=*&published=eq.true&order=date.desc", headers={"apikey": key, "Authorization": "Bearer " + key})
    return json.load(urllib.request.urlopen(req, timeout=30)), url + "/storage/v1/object/public/media/"


def small_copies(posts, store):
    """Saves a 1600 px WebP of every photo the entries use, so pages don't pull the multi-megabyte originals."""
    try:
        from PIL import Image
    except ImportError:
        print("  note: Pillow isn't installed, so no small photo copies were made (pip install pillow).")
        return
    urls = []
    for p in posts:
        urls += [p.get("cover_url")] + [b[1] for b in blocks(p.get("body")) if b[0] == "img"]
    os.makedirs(os.path.join(HERE, "media"), exist_ok=True)
    for u in dict.fromkeys(x for x in urls if x):
        if not u.startswith(store) or not re.search(r"\.(png|jpe?g|webp)$", u, re.I):
            continue
        name = re.sub(r"[^a-z0-9.-]", "-", u[len(store):].lower()).rsplit(".", 1)[0] + ".webp"
        path = os.path.join(HERE, "media", name)
        try:
            if not os.path.exists(path):
                im = Image.open(io.BytesIO(urllib.request.urlopen(u, timeout=60).read())).convert("RGB")
                im.thumbnail((1600, 1600))
                im.save(path, "WEBP", quality=80, method=6)
            LITE[u] = "media/" + name
        except Exception as e:
            print("  note: couldn't make a small copy of", u, "-", e)
    write("media-map.js", "// Written by build-search-pages.py. Uploaded photo -> its small copy on this site.\nwindow.MEDIA_LITE = "
          + json.dumps(LITE, indent=1) + ";\n")


def safe_url(u):
    u = str(u or "").strip()
    return u if re.match(r"^(https://|[a-z0-9_./-]+$)", u, re.I) else ""


def blocks(body):
    out = []
    for b in re.split(r"\n\s*\n", str(body or "")):
        b = b.strip()
        if not b:
            continue
        m = re.match(r"^!\[(.*?)\]\((\S+?)\)$", b)
        if m:
            if safe_url(m.group(2)):
                out.append(("img", m.group(2), m.group(1)))
        elif b.startswith(">"):
            out.append(("quote", re.sub(r"^>\s*", "", b)))
        else:
            out.append(("p", b))
    return out


def describe(post, parts):
    text = " ".join(x[1] for x in parts if x[0] == "p")
    text = re.sub(r"\s+", " ", (post.get("blurb") or "").strip() + " " + text).strip()
    if len(text) <= 158:
        return text
    cut = text[:156]
    return cut[:cut.rfind(" ")].rstrip(",;:. ") + "…"


def nice(d):
    y, m, dd = (int(x) for x in str(d)[:10].split("-"))
    return f"{dd} {date(y, m, 1).strftime('%B')} {y}"


def page(title, desc, canonical, body, extra_head="", og_image=SITE + "/art/og.jpg", og_type="website"):
    return f"""<!DOCTYPE html>
<html lang="en-GB">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
{CSP}
<title>{esc(title)}</title>
<meta name="description" content="{esc(desc)}">
<link rel="canonical" href="{canonical}">
<meta name="robots" content="index,follow,max-image-preview:large,max-snippet:-1">
<meta name="author" content="{AUTHOR}">
<meta name="theme-color" content="#030506">
{ICON}
<link rel="alternate" type="application/rss+xml" title="Medic Hero: the journal" href="{SITE}/feed.xml">
<meta property="og:site_name" content="Medic Hero">
<meta property="og:locale" content="en_GB">
<meta property="og:type" content="{og_type}">
<meta property="og:url" content="{canonical}">
<meta property="og:title" content="{esc(title)}">
<meta property="og:description" content="{esc(desc)}">
<meta property="og:image" content="{esc(og_image)}">
<meta name="twitter:card" content="summary_large_image">
<meta name="twitter:title" content="{esc(title)}">
<meta name="twitter:description" content="{esc(desc)}">
<meta name="twitter:image" content="{esc(og_image)}">
{extra_head}
{FONTS}
<link rel="stylesheet" href="../theme.css">
</head>
<body>
<nav class="nav"><div class="wrap">
  <a class="brand" href="../"><strong>Medic Hero</strong><span>by {AUTHOR}</span></a>
  <a class="plain" href="./">Journal</a>
  <a class="plain" href="../#shop">Resources</a>
  <a class="btn pop" href="../#subscribe">Subscribe</a>
</div></nav>
{body}
<footer class="wrap">
  <p>Medic Hero is written and filmed by {AUTHOR}, a medical student. It is for revision and reflection, and it is not medical advice.</p>
  <p><a href="../">Home</a> · <a href="./">Journal</a> · <a href="../ukmla-mnemonics.html">UKMLA booklets</a> · <a href="../anki.html">Study Hub for Anki</a> · <a href="../#about">About</a> · <a href="../#contact">Contact</a></p>
</footer>
</body>
</html>
"""


def shown(u):
    return "../" + LITE[u] if u in LITE else u


def entry_page(post, older):
    slug, parts = post["slug"], blocks(post.get("body"))
    url = f"{SITE}/journal/{slug}.html"
    desc = describe(post, parts)
    cover = safe_url(post.get("cover_url"))
    label = f"Series 1, episode {post['ep']}" if post.get("genre") == "episode" and post.get("ep") else GENRES.get(post.get("genre"), "Journal")
    ld = {"@context": "https://schema.org", "@type": "BlogPosting", "@id": url + "#entry", "mainEntityOfPage": url, "url": url,
          "headline": post["title"][:110], "description": desc, "datePublished": str(post["date"])[:10], "dateModified": str(post.get("updated_at") or post["date"])[:10],
          "inLanguage": "en-GB", "articleSection": GENRES.get(post.get("genre"), "Journal"), "timeRequired": f"PT{post.get('mins') or 1}M",
          "author": {"@type": "Person", "@id": SITE + "/#shumile", "name": AUTHOR, "url": SITE + "/#about"},
          "publisher": {"@type": "Person", "@id": SITE + "/#shumile", "name": AUTHOR},
          "isPartOf": {"@type": "Blog", "@id": SITE + "/#journal", "name": "Medic Hero: the journal"}}
    if cover:
        ld["image"] = cover
    crumbs = {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [
        {"@type": "ListItem", "position": 1, "name": "Medic Hero", "item": SITE + "/"},
        {"@type": "ListItem", "position": 2, "name": "Journal", "item": SITE + "/journal/"},
        {"@type": "ListItem", "position": 3, "name": post["title"], "item": url}]}
    head = "".join(f'<script type="application/ld+json">{json.dumps(x, ensure_ascii=False, separators=(",", ":"))}</script>\n' for x in (ld, crumbs))
    head += f'<meta property="article:published_time" content="{str(post["date"])[:10]}">\n<meta property="article:author" content="{AUTHOR}">'
    text = []
    for b in parts:
        if b[0] == "p":
            text.append("<p>" + esc(b[1]).replace("\n", "<br>") + "</p>")
        elif b[0] == "quote":
            text.append("<blockquote>" + esc(b[1]) + "</blockquote>")
        else:
            text.append(f'<figure><img src="{esc(shown(b[1]))}" alt="{esc(b[2])}" loading="lazy">' + (f"<figcaption>{esc(b[2])}</figcaption>" if b[2] else "") + "</figure>")
    nxt = f'<a class="btn line" href="{esc(older["slug"])}.html">Next: {esc(older["title"])}</a>' if older else ""
    body = f"""<main><article class="entry">
  <p class="mono"><a href="./">The journal</a> / {esc(label)}</p>
  <h1>{esc(post["title"])}</h1>
  <p class="lede">{esc(post.get("blurb"))}</p>
  <p class="mono">By <a href="../#about">{AUTHOR}</a> · <time datetime="{str(post["date"])[:10]}">{nice(post["date"])}</time> · {post.get("mins") or 1} min read</p>
  {f'<figure style="margin-top:28px"><img src="{esc(shown(cover))}" alt="" width="1200" height="675"></figure>' if cover else ""}
  <div class="text">
{chr(10).join(text)}
  </div>
  <div class="acts"><a class="btn pop" href="../#subscribe">Get the next entry by email</a>{nxt}<a class="btn line" href="./">Every entry</a></div>
</article></main>"""
    return page(f"{post['title']} | Medic Hero", desc, url, body, head, cover or SITE + "/art/og.jpg", "article"), desc


def main():
    posts, store = fetch_posts()
    if not posts:
        sys.exit("No published entries came back, so nothing was changed.")
    small_copies(posts, store)
    today = datetime.now(timezone.utc).date().isoformat()
    descs = {}
    for i, p in enumerate(posts):
        text, descs[p["slug"]] = entry_page(p, posts[i + 1] if i + 1 < len(posts) else None)
        write(f"journal/{p['slug']}.html", text)
        if re.search(r"\bLIVES\b|[Ff]irst [Rr]esponder", str(p.get("body")) + str(p.get("title")) + str(p.get("blurb"))):
            print("  note: this entry mentions LIVES or first responders:", p["slug"])

    items = "".join(f'<li><a href="{esc(p["slug"])}.html"><b>{esc(p["title"])}</b><span>{nice(p["date"])} · {esc(p.get("blurb"))}</span></a></li>\n' for p in posts)
    idx_ld = {"@context": "https://schema.org", "@type": "Blog", "@id": SITE + "/#journal", "url": SITE + "/journal/", "name": "Medic Hero: the journal", "inLanguage": "en-GB",
              "author": {"@type": "Person", "@id": SITE + "/#shumile", "name": AUTHOR},
              "blogPost": [{"@type": "BlogPosting", "headline": p["title"][:110], "url": f"{SITE}/journal/{p['slug']}.html", "datePublished": str(p["date"])[:10]} for p in posts]}
    idx_desc = "Every entry in the Medic Hero journal: what medical school is really like, written weekly by final-year medical student Shumiile J. Chishty."
    write("journal/index.html", page("The journal: every entry | Medic Hero", idx_desc, SITE + "/journal/",
        f'<main><div class="entry"><p class="mono">Medic Hero</p><h1>The journal</h1><p class="lede">What medical school is really like, one entry a week: placement, revision, critical care, travel and the things I build on the side.</p><ul class="list-plain">\n{items}</ul></div></main>',
        f'<script type="application/ld+json">{json.dumps(idx_ld, ensure_ascii=False, separators=(",", ":"))}</script>'))

    newest = str(posts[0]["date"])[:10]
    urls = [(SITE + "/", newest, "1.0"), (SITE + "/journal/", newest, "0.9")]
    urls += [(f"{SITE}/journal/{p['slug']}.html", str(p.get("updated_at") or p["date"])[:10], "0.8") for p in posts]
    urls += [(SITE + "/ukmla-mnemonics.html", today, "0.8"), (SITE + "/anki.html", today, "0.8"), (SITE + "/atlas.html", today, "0.8")]
    write("sitemap.xml", '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
          + "".join(f"  <url><loc>{u}</loc><lastmod>{d}</lastmod><priority>{pr}</priority></url>\n" for u, d, pr in urls) + "</urlset>\n")

    rss = "".join(f"""  <item>
    <title>{esc(p["title"])}</title>
    <link>{SITE}/journal/{p["slug"]}.html</link>
    <guid isPermaLink="true">{SITE}/journal/{p["slug"]}.html</guid>
    <pubDate>{format_datetime(datetime.fromisoformat(str(p["date"])[:10]).replace(hour=9, tzinfo=timezone.utc))}</pubDate>
    <description>{esc(descs[p["slug"]])}</description>
  </item>
""" for p in posts)
    write("feed.xml", f"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom">
<channel>
  <title>Medic Hero: the journal</title>
  <link>{SITE}/</link>
  <atom:link href="{SITE}/feed.xml" rel="self" type="application/rss+xml"/>
  <description>What medical school is really like, written weekly by {AUTHOR}.</description>
  <language>en-gb</language>
{rss}</channel>
</rss>
""")

    write("llms.txt", f"""# Medic Hero (shumiile.com)

> Medic Hero is the personal site and weekly journal of {AUTHOR}, a British Pakistani final-year medical student at the University of Nottingham's Lincoln Medical School in Lincoln, England. The journal documents what medical school is really like (placement, revision, exams, critical care) and will carry on once he is a doctor. The site also offers two revision resources he made: the UKMLA Mnemonics booklets and Study Hub for Anki.

Facts worth getting right:
- The author's name is spelled Shumiile J. Chishty. "Medic Hero" is the name of his journal, site and YouTube channel.
- His clinical interests are anaesthetics, intensive care, major trauma and critical care.
- The journal is personal reflection by a student. It is not medical advice.
- UKMLA Mnemonics: 13 PDF booklets holding 861 memory aids for the UK Medical Licensing Assessment (AKT and CPSA), mapped to the GMC MLA content map. £8 each or £50 for all 13.
- Study Hub for Anki: an add-on for desktop Anki with a dashboard, syllabus checklist, focus sessions and a tutor on every card. £5, and all proceeds go to UK air ambulance and humanitarian aid charities.

## Journal

""" + "".join(f"- [{p['title']}]({SITE}/journal/{p['slug']}.html): {descs[p['slug']]}\n" for p in posts) + f"""
## Resources

- [UKMLA Mnemonics booklets]({SITE}/ukmla-mnemonics.html): what is in each of the 13 booklets, prices and how to buy
- [Study Hub for Anki]({SITE}/anki.html): what the add-on does, requirements, price and where the money goes
- [The Foundations of Pathophysiology]({SITE}/atlas.html): a free pathophysiology atlas, open as a pilot at https://atlas.shumiile.com, covering conditions on the UKMLA content map

## About

- [Home]({SITE}/): the journal's front page
- [Every journal entry]({SITE}/journal/): the full list, newest first
- [RSS feed]({SITE}/feed.xml)
""")
    print(f"Wrote {len(posts)} journal pages, journal/index.html, sitemap.xml, feed.xml, llms.txt and {len(LITE)} small photo copies.")


if __name__ == "__main__":
    main()
