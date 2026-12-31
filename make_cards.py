#!/usr/bin/env python3
"""Draw a sharp 16:9 card for every live channel and point the catalogs at it.

  python make_cards.py            draw what's new, then update the catalogs (after generate.py)
  python make_cards.py --only a,b  only catalogs whose file name contains one of these (to try a design)

A channel that is one show (cards.json) gets the show's own picture and title; a network gets its logo,
on a card in the logo's colours; a channel with no picture anywhere gets its name in type.
Cards are kept in cards/ and drawn once; delete one to draw it again. Needs Pillow.
"""
import collections
import colorsys
import concurrent.futures
import glob
import hashlib
import io
import json
import os
import re
import sys
import urllib.request

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

ROOT = os.path.dirname(os.path.abspath(__file__))
BASE = 'https://kellogs12.github.io/world-live-tv-stremio/'
LOGOS = 'https://raw.githubusercontent.com/tv-logo/tv-logos/main/'
W, H = 800, 450
DESIGN = '1'  # raise it to draw every card again
COUNTRIES = {'au': 'australia', 'nz': 'new-zealand', 'uk': 'united-kingdom', 'us': 'united-states',
             'ca': 'canada', 'novelas': 'spain'}
FONT = os.path.join(ROOT, 'fonts', 'bebas_neue.ttf')


def norm(s):
    return re.sub(r'[^a-z0-9]+', '', s.lower().replace('&', 'and').replace('é', 'e'))


def strip(name):
    name = re.sub(r'\(.*?\)', '', name.split(' — ')[0])
    name = re.sub(r'\b(24/7|vault|channel|classics?|reloaded|replays|archives|animated|temp|reality we tv|we tv|'
                  r'by (a&e|history|lifetime|lionsgate|dust))\b', '', name, flags=re.I)
    return re.sub(r'\s+', ' ', name).strip(' -:')


def key(name):
    return norm(strip(name)) or norm(name)


def plain(name):
    """The name as it's typed on a card."""
    name = re.sub(r'\(.*?\)|24/7| - Rakuten TV', '', name.split(' — ')[0].replace('’', "'"))
    return re.sub(r'\s+', ' ', re.sub(r'[^\x20-\x7eÀ-ÿĀ-ſ]+', ' ', name)).strip(' -:').upper()


def get(url):
    headers = {'User-Agent': 'Mozilla/5.0 (channel-cards)'}
    if url.startswith('https://api.github.com/') and os.environ.get('GITHUB_TOKEN'):
        headers['Authorization'] = 'Bearer ' + os.environ['GITHUB_TOKEN']  # else shared runners hit the hourly limit
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.read(12_000_000)


def picture(url):
    try:
        im = Image.open(io.BytesIO(get(url)))
        im.load()
        return im
    except Exception:  # noqa: BLE001  (gone, blocked or not a picture: the next choice is used)
        return None


def cover(im, w=W, h=H):
    s = max(w / im.width, h / im.height)
    im = im.convert('RGB').resize((round(im.width * s), round(im.height * s)), Image.LANCZOS)
    x, y = (im.width - w) // 2, (im.height - h) // 3
    return im.crop((x, y, x + w, y + h))


def shade(im, strength=215):
    """Darker towards the bottom, so a title reads on any picture."""
    mask = Image.linear_gradient('L').resize((W, H)).point(lambda v: max(0, v - 95) * strength // 160)
    return Image.composite(Image.new('RGB', (W, H), (6, 6, 10)), im, mask)


def show_card(imdb, name, data):
    bg = picture('https://images.metahub.space/background/medium/%s/img' % imdb)
    if not bg or bg.width < 700:
        return None
    card = shade(cover(bg))
    if imdb in data['titled']:
        return card
    logo = None if imdb in data['wrong_logo'] else picture('https://images.metahub.space/logo/medium/%s/img' % imdb)
    if logo:
        logo = trim(logo.convert('RGBA'))
        s = min(W * .52 / logo.width, H * .34 / logo.height)
        logo = logo.resize((max(1, round(logo.width * s)), max(1, round(logo.height * s))), Image.LANCZOS)
        card.paste(logo, (38, H - 34 - logo.height), logo)
    else:
        words, size = plain(name), 84
        while ImageDraw.Draw(card).textlength(words, ImageFont.truetype(FONT, size)) > W - 90 and size > 34:
            size -= 4
        ImageDraw.Draw(card).text((40, H - 36), words, (255, 255, 255), ImageFont.truetype(FONT, size), anchor='ls')
    return card


def trim(im):
    box = im.getchannel('A').point(lambda a: 255 if a > 12 else 0).getbbox()
    return im.crop(box) if box else im


def gradient(rgb, light=False):
    """A soft diagonal of one colour."""
    h, s, v = colorsys.rgb_to_hsv(*[c / 255 for c in rgb])
    pair = [(h, s * .03, .97), (h, s * .06, .83)] if light else [(h, min(s, .82), .46), (h, min(s, .9), .13)]
    a, b = [tuple(round(c * 255) for c in colorsys.hsv_to_rgb(*p)) for p in pair]
    down = Image.linear_gradient('L').resize((W, H))
    across = Image.linear_gradient('L').rotate(90).resize((W, H))
    return Image.composite(Image.new('RGB', (W, H), b), Image.new('RGB', (W, H), a), Image.blend(down, across, .45))


def colour_for(name):
    hue = int(hashlib.md5(name.encode()).hexdigest()[:4], 16) / 65535
    return tuple(round(c * 255) for c in colorsys.hsv_to_rgb(hue, .55, .8))


def logo_card(im, name):
    im = im.convert('RGBA')
    im.thumbnail((1400, 1400), Image.LANCZOS)
    solid = im.getchannel('A').getextrema()[0] > 200
    if solid:
        rgb = im.convert('RGB')
        edge = [rgb.getpixel(p) for p in ((2, 2), (im.width - 3, 2), (2, im.height - 3), (im.width - 3, im.height - 3))]
        if max(max(c) - min(c) for c in zip(*edge)) > 24:
            if im.width / im.height > 1.3 and im.width >= 500:
                return cover(im)  # already a wide picture
            back = cover(im).filter(ImageFilter.GaussianBlur(38)).point(lambda v: v * 6 // 10)
            return place(back, im, .8, .8)
        # a plain background: carry it on over the whole card, and use what's drawn on it
        flat = tuple(sorted(c)[1] for c in zip(*edge))
        box = ImageChops.difference(rgb, Image.new('RGB', im.size, flat)).convert('L').point(
            lambda v: 255 if v > 18 else 0).getbbox()
        if ImageChops.difference(rgb, Image.new('RGB', im.size, flat)).convert('L').getextrema()[1] < 45:
            return None  # a pale placeholder, not a logo
        return place(Image.new('RGB', (W, H), flat), im.crop(box) if box else im, .6, .56)
    im = trim(im)
    small = im.copy()
    small.thumbnail((90, 90))
    seen = [p for p in getattr(small, 'get_flattened_data', small.getdata)() if p[3] > 160]
    if len(seen) < 12:
        return None
    vivid = [p for p in seen if max(p[:3]) > 60 and (max(p[:3]) - min(p[:3])) / max(p[:3]) > .35]
    lum = sorted(.3 * p[0] + .59 * p[1] + .11 * p[2] for p in seen)
    dark = sum(v < 75 for v in lum) / len(lum)
    white = sum(v > 200 for v in lum) / len(lum)
    base = colour_for(name)
    if vivid:
        base = collections.Counter(tuple(c // 32 * 32 + 16 for c in p[:3]) for p in vivid).most_common(1)[0][0]
    if dark > .3 and white < .25 or dark > .12 and white < .05:
        return place(gradient(base, light=True), im, .6, .56)
    # a logo that is mostly one colour would sink into a card of that colour: a near-black one instead
    if len(vivid) > len(seen) * .5:
        h, s, _ = colorsys.rgb_to_hsv(*[c / 255 for c in base])
        back = gradient(tuple(round(c * 255) for c in colorsys.hsv_to_rgb(h, s * .45, .5)))
        back = back.point(lambda v: v * 6 // 10)
        if lum[len(lum) // 2] < 95:
            back = gradient(base, light=True)
        return place(back, im, .6, .56)
    return place(gradient(base), im, .6, .56)


def place(card, im, wide, high):
    im = im.convert('RGBA')
    s = min(W * wide / im.width, H * high / im.height, 3)
    im = im.resize((max(1, round(im.width * s)), max(1, round(im.height * s))), Image.LANCZOS)
    card.paste(im, ((W - im.width) // 2, (H - im.height) // 2), im)
    return card


def tape_card(logo, name):
    """A recorded Toonami block: the logo, and which one it is."""
    card = gradient(colour_for(name))
    logo = trim(logo.convert('RGBA'))
    s = 400 / logo.width
    logo = logo.resize((400, round(logo.height * s)), Image.LANCZOS)
    card.paste(logo, (200, 150), logo)
    label = re.sub(r'^Toonertia #\d+: |Toonami:? ?', '', name.replace("Toonami's ", '')).upper()
    draw, size = ImageDraw.Draw(card), 62
    label = re.sub(r'^& |^BLOCK$', '', re.sub(r'\(|\)', '', label)).strip()
    while draw.textlength(label, ImageFont.truetype(FONT, size)) > W - 120 and size > 30:
        size -= 2
    font = ImageFont.truetype(FONT, size)
    draw.text(((W - draw.textlength(label, font)) / 2, 262), label, (255, 255, 255), font)
    return card


def text_card(name):
    words = plain(name).split()
    if not words or sum(len(w) for w in words) < 2:
        return None
    card = gradient(colour_for(name))
    draw = ImageDraw.Draw(card)
    for size in range(150, 40, -6):
        font, lines = ImageFont.truetype(FONT, size), ['']
        for w in words:
            joined = (lines[-1] + ' ' + w).strip()
            if draw.textlength(joined, font) <= W - 130 or not lines[-1]:
                lines[-1] = joined
            else:
                lines.append(w)
        if len(lines) <= 3 and len(lines) * size < H - 110 and all(draw.textlength(x, font) <= W - 130 for x in lines):
            break
    y = (H - len(lines) * size * .95) / 2 + size * .03
    for x in lines:
        draw.text(((W - draw.textlength(x, font)) / 2, y), x, (255, 255, 255), font)
        y += size * .95
    return card


def logo_library():
    tree = json.loads(get('https://api.github.com/repos/tv-logo/tv-logos/git/trees/main?recursive=1'))['tree']
    found = collections.defaultdict(list)
    for path in (t['path'] for t in tree):
        m = re.match(r'(?:countries|misc)/([a-z-]+)/(?:.*/)?([^/]+)\.png$', path)
        if m and not re.search(r'mosaic|obsolete|old|custom|screen-bug', path):
            # sky-news-uk.png is "Sky News" in the UK folder
            found[norm(re.sub(r'(-(hz|int|[a-z]{2}))+$', '', m[2]))].append((m[1], path))
    return found


def library_logo(name, region, library):
    options = library.get(key(name)) or library.get(re.sub(r'(hd|sd|tv)$', '', key(name))) or []
    home = COUNTRIES.get(region)
    order = [home, 'united-states', 'international', 'united-kingdom', 'australia', 'world-latin-america', 'canada']
    ranked = sorted((order.index(c), len(p), p) for c, p in options if c in order)
    return ranked[0][2] if ranked else None


def draw(job):
    name, region, own, pool, data, library = job
    show = data['shows'].get(key(name))
    if not show and re.search(r'VHS|Toonertia #', name):
        # a tape of several shows: a different one of them each time, so the row isn't one picture
        shows = list(dict.fromkeys(i for word, i in data['tapes'] if word.lower() in name.lower()))
        number = re.search(r'#(\d+)', name)
        show = shows[int(number[1]) % len(shows)] if shows and number else (shows or [None])[0]
    if show:
        card = show_card(show, name, data)
        if card:
            return card, 'show'
    if re.search(r'Toonertia|TOONERTIA|Toonami', name) and 'toonami' in library:
        own_path = library_logo('Toonami', 'us', library)
        if name.startswith('Toonertia #'):
            return tape_card(picture(LOGOS + own_path), name), 'tape'
    else:
        own_path = data['logos'].get(key(name))
        if own_path is None:
            own_path = library_logo(name, region, library)
    if own_path == '':
        return text_card(name), 'text'
    if own_path:
        im = picture(LOGOS + own_path)
        card = im and logo_card(im, name)
        if card:
            return card, 'logo'
    # its own logo, or the one the same channel has in another list
    for url in [own] + [u for u in pool.get(key(name), []) if u != own][:3]:
        im = None if url.endswith('/assets/icon.png') or 'spelunkr.tv/og/' in url and 'spelunkr.tv/og/' not in own else picture(url)
        if im and max(im.size) >= 160:
            card = logo_card(im, name)
            if card:
                return card, 'own'
    return text_card(name), 'text'


def main():
    only = sys.argv[sys.argv.index('--only') + 1].split(',') if '--only' in sys.argv else None
    with open(os.path.join(ROOT, 'cards.json'), encoding='utf-8') as f:
        data = json.load(f)
    os.makedirs(os.path.join(ROOT, 'cards'), exist_ok=True)
    catalogs, jobs, pool = {}, {}, collections.defaultdict(list)
    for path in sorted(glob.glob(os.path.join(ROOT, '*', 'catalog', 'tv', '**', '*.json'), recursive=True)):
        if only and not any(o in os.path.basename(path) for o in only):
            continue
        with open(path, encoding='utf-8') as f:
            catalogs[path] = json.load(f)
        region = os.path.relpath(path, ROOT).split(os.sep)[0]
        for m in catalogs[path]['metas']:
            if '/cards/' in m['poster']:
                continue
            file = hashlib.sha1('\n'.join([DESIGN, m['name'], m['poster']]).encode()).hexdigest()[:14] + '.webp'
            jobs.setdefault(file, (m['name'], region, m['poster'], pool, data))
            if not m['poster'].endswith('/assets/icon.png') and m['poster'] not in pool[key(m['name'])]:
                pool[key(m['name'])].append(m['poster'])
            m['_card'] = file
    todo = [f for f in jobs if not os.path.exists(os.path.join(ROOT, 'cards', f))]
    try:
        library = logo_library() if todo else {}
    except OSError as e:
        # cards are drawn once, so without the logos wait for the next run: the old picture stays meanwhile
        print('No logo list (%s): new cards wait' % e)
        library, todo = {}, []
    counts = collections.Counter()

    def make(file):
        try:
            card, kind = draw((*jobs[file], library))
        except Exception as e:  # noqa: BLE001  (one odd picture mustn't stop the rest)
            print('Skipped %s: %r' % (jobs[file][0], e))
            card, kind = None, 'none'
        if card:
            card.save(os.path.join(ROOT, 'cards', file), 'WEBP', quality=84, method=6)
        counts[kind if card else 'none'] += 1

    with concurrent.futures.ThreadPoolExecutor(12) as workers:
        list(workers.map(make, todo))
    print('Drew', dict(counts))

    for path, content in catalogs.items():
        folder = os.path.join(ROOT, os.path.relpath(path, ROOT).split(os.sep)[0], 'meta', 'tv')
        for m in content['metas']:
            file = m.pop('_card', None)
            if not file or not os.path.exists(os.path.join(ROOT, 'cards', file)):
                continue
            m['poster'], m['posterShape'] = BASE + 'cards/' + file, 'landscape'
            one = os.path.join(folder, m['id'] + '.json')
            if os.path.exists(one):
                with open(one, encoding='utf-8') as f:
                    whole = json.load(f)
                whole['meta'].pop('logo', None)  # it's on the picture
                whole['meta'].update(poster=m['poster'], posterShape='landscape', background=m['poster'])
                with open(one, 'w', encoding='utf-8') as f:
                    json.dump(whole, f, ensure_ascii=False, separators=(',', ':'))
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(content, f, ensure_ascii=False, separators=(',', ':'))
    # cards no channel uses any more
    if not only:
        used = {m['poster'].rsplit('/', 1)[1] for c in catalogs.values() for m in c['metas'] if '/cards/' in m['poster']}
        for file in os.listdir(os.path.join(ROOT, 'cards')):
            if file.endswith('.webp') and file not in used:
                os.remove(os.path.join(ROOT, 'cards', file))


if __name__ == '__main__':
    main()
