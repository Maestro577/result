#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
analyze.py — считает статистику по экспорту Telegram Desktop и пишет stats.json,
который подхватывает index.html (карточки «Год в цифрах» и «Слова года»).

Запуск:
    python analyze.py old.html new.html
    python analyze.py messages/          # все *.html из папки

Только стандартная библиотека Python 3. Ничего доустанавливать не нужно.

Что считается:
  - сообщения всего и отдельно по каждому автору;
  - самый активный месяц и самый болтливый день;
  - самая длинная непрерывная сессия (пауза между сообщениями <= 20 минут) + самая поздняя ночная;
  - фото, стикеры, голосовые, кружочки (справочно, для сверки с 698);
  - частые слова, маркеры «люблю», «скучаю», «доброе утро», «спокойной ночи»;
  - топ эмодзи.
"""

import sys
import os
import re
import json
import glob
from html.parser import HTMLParser
from datetime import datetime, timedelta
from collections import Counter

VOID = {'br', 'img', 'meta', 'link', 'hr', 'input', 'source', 'path',
        'area', 'base', 'col', 'embed', 'param', 'track', 'wbr'}

MONTHS_NOM = ['январь', 'февраль', 'март', 'апрель', 'май', 'июнь',
              'июль', 'август', 'сентябрь', 'октябрь', 'ноябрь', 'декабрь']
MONTHS_GEN = ['января', 'февраля', 'марта', 'апреля', 'мая', 'июня',
              'июля', 'августа', 'сентября', 'октября', 'ноября', 'декабря']

DATE_RE = re.compile(r'(\d{2})\.(\d{2})\.(\d{4})(?:\s+(\d{1,2}):(\d{2})(?::(\d{2}))?)?')
TOKEN_RE = re.compile(r'[а-яёa-z]+', re.I)

STOP = set("""
и в не на я ты он она оно мы вы они что чтобы как это так вот а но да же ли бы то
всё все уже или если еще ещё меня тебя его её ее нам вам нас вас мне тебе ему ей им
обо о об при для без по до из от со с у к за над под про через чем кого чего какой
какая какие какое тут там тогда когда где куда откуда почему зачем сколько такой
такая такие такую этот эта эти этого этой этом ту тот та те ну ага угу ой ах ох эх
будет будешь буду быть есть был была было были можно нельзя надо нужно очень просто
только тоже также даже ведь конечно сейчас тебе тебя тобой твоё твоя твой мой моя
моё мои своё свой своя свои нас ним ними нами ими оно либо так-то вообще блин типа
""".split())


class ExportParser(HTMLParser):
    """Разбирает HTML экспорта Telegram Desktop (.message / .from_name / .date / .text / .media_*)."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.messages = []
        self.depth = 0
        self.cur = None
        self.msg_depth = None
        self.text_depth = None
        self.from_depth = None
        self.text_buf = []
        self.from_buf = []

    # <br/> и прочие самозакрывающиеся — считаем как открывающие без изменения вложенности
    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        classes = (a.get('class') or '').split()
        if tag not in VOID:
            self.depth += 1

        if tag == 'div' and 'message' in classes:
            self.cur = {'date': '', 'from': '', 'media': set(),
                        'service': 'service' in classes}
            self.msg_depth = self.depth
            self.text_depth = None
            self.from_depth = None
            self.text_buf = []
            self.from_buf = []
            return

        if self.cur is None:
            return

        if tag == 'div' and 'from_name' in classes and self.from_depth is None:
            self.from_depth = self.depth
            self.from_buf = []

        if tag == 'div' and 'date' in classes and 'details' in classes:
            self.cur['date'] = a.get('title') or a.get('datetime') or ''

        if tag == 'div' and 'text' in classes and self.text_depth is None:
            self.text_depth = self.depth
            self.text_buf = []

        for c in classes:
            if c.startswith('media_'):
                self.cur['media'].add(c)

    def handle_data(self, data):
        if self.cur is None:
            return
        if self.from_depth is not None and self.depth >= self.from_depth:
            self.from_buf.append(data)
        if self.text_depth is not None and self.depth >= self.text_depth:
            self.text_buf.append(data)

    def handle_endtag(self, tag):
        if tag in VOID:
            return
        if self.cur is not None:
            if self.from_depth is not None and self.depth <= self.from_depth:
                self.cur['from'] = ''.join(self.from_buf).strip()
                self.from_depth = None
            if self.text_depth is not None and self.depth <= self.text_depth:
                self.text_depth = None
            if self.msg_depth is not None and self.depth == self.msg_depth:
                self.cur['text'] = ''.join(self.text_buf).strip()
                self.messages.append(self.cur)
                self.cur = None
                self.msg_depth = None
        self.depth -= 1


def parse_date(s):
    if not s:
        return None
    m = DATE_RE.search(s)
    if not m:
        return None
    d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
    hh = int(m.group(4) or 0)
    mm = int(m.group(5) or 0)
    ss = int(m.group(6) or 0)
    try:
        return datetime(y, mo, d, hh, mm, ss)
    except ValueError:
        return None


def parse_file(path):
    with open(path, 'r', encoding='utf-8', errors='replace') as f:
        html = f.read()
    if '<div class="message' not in html:
        return []
    p = ExportParser()
    p.feed(html)
    out = []
    for m in p.messages:
        m['dt'] = parse_date(m.get('date'))
        out.append(m)
    return out


def fmt_num(n):
    return format(int(n), ',').replace(',', ' ')


def fmt_day(iso):
    y, m, d = iso.split('-')
    return '%d %s %s' % (int(d), MONTHS_GEN[int(m) - 1], y)


def fmt_dt(dt):
    return '%d %s %s, %02d:%02d' % (dt.day, MONTHS_GEN[dt.month - 1], dt.year, dt.hour, dt.minute)


def is_emoji(ch):
    o = ord(ch)
    if o in (0xFE0F, 0xFE0E, 0x200D):
        return False
    return (0x1F000 <= o <= 0x1FAFF) or (0x2600 <= o <= 0x27BF) or o in (0x2764, 0x2B50, 0x2728)


def main():
    args = sys.argv[1:]
    files = []
    for a in args:
        if os.path.isdir(a):
            files += sorted(glob.glob(os.path.join(a, '*.html')))
        else:
            files.append(a)
    if not files:
        files = sorted(glob.glob('*.html'))

    # отбрасываем index.html и всё, что не похоже на экспорт
    files = [f for f in files if os.path.isfile(f) and os.path.basename(f).lower() != 'index.html']
    if not files:
        print('Не найдено файлов экспорта. Пример: python analyze.py old.html new.html')
        return

    msgs = []
    for f in files:
        got = parse_file(f)
        print('%-28s %s сообщений' % (os.path.basename(f), fmt_num(len(got))))
        msgs += got

    msgs = [m for m in msgs if m.get('dt')]
    msgs.sort(key=lambda m: m['dt'])
    if not msgs:
        print('Сообщений с датами не найдено. Проверь, что это HTML экспорта Telegram Desktop.')
        return

    total = len(msgs)
    by_author = Counter(m['from'] or 'без имени' for m in msgs)
    months = Counter(m['dt'].strftime('%Y-%m') for m in msgs)
    days = Counter(m['dt'].strftime('%Y-%m-%d') for m in msgs)

    photos = sum(1 for m in msgs if 'media_photo' in m['media'])
    stickers = sum(1 for m in msgs if 'media_sticker' in m['media'])
    voices = sum(1 for m in msgs if 'media_voice_message' in m['media'])
    rounds = sum(1 for m in msgs if 'media_round_video' in m['media'])

    # самая длинная непрерывная сессия (пауза между сообщениями <= 20 минут)
    best = {'minutes': 0.0, 'start': None, 'end': None, 'count': 0}
    seg_start = None
    prev = None
    seg_count = 0
    for m in msgs:
        dt = m['dt']
        if prev is not None and (dt - prev) <= timedelta(minutes=20):
            seg_count += 1
        else:
            seg_start = dt
            seg_count = 1
        prev = dt
        dur = (dt - seg_start).total_seconds() / 60.0
        if dur > best['minutes']:
            best = {'minutes': dur, 'start': seg_start, 'end': dt, 'count': seg_count}

    # самая поздняя ночная точка
    night = max((m['dt'] for m in msgs if m['dt'].hour in (0, 1, 2, 3, 4, 5)), default=None)

    # слова и маркеры
    markers = {'люблю': 0, 'скучаю': 0, 'доброе утро': 0, 'спокойной ночи': 0}
    words = Counter()
    emojis = Counter()
    for m in msgs:
        txt = m['text']
        if not txt:
            continue
        low = txt.lower().replace('ё', 'е')
        for k in markers:
            markers[k] += low.count(k)
        for w in TOKEN_RE.findall(low):
            if len(w) < 3 or w in STOP:
                continue
            words[w] += 1
        for ch in txt:
            if is_emoji(ch):
                emojis[ch] += 1

    # ---- карточки для сайта ----
    cards = [{'label': 'сообщений всего', 'value': total}]

    for name, n in by_author.most_common():
        cards.append({'label': 'сообщений от «%s»' % name, 'value': n})

    ym, mcount = months.most_common(1)[0]
    y, mo = ym.split('-')
    cards.append({
        'label': 'сообщений в самый активный месяц',
        'value': mcount,
        'hint': '%s %s' % (MONTHS_NOM[int(mo) - 1], y),
    })

    d_iso, dcount = days.most_common(1)[0]
    cards.append({
        'label': 'сообщений в самый болтливый день',
        'value': dcount,
        'hint': fmt_day(d_iso),
    })

    if best['minutes'] >= 30 and best['start'] is not None:
        cards.append({
            'label': 'минут подряд без остановки',
            'value': int(round(best['minutes'])),
            'hint': '%s — %s, %s сообщений' % (
                fmt_dt(best['start']), fmt_dt(best['end']).split(', ')[-1], fmt_num(best['count'])),
        })

    if night is not None:
        cards.append({
            'label': 'самое позднее ночное сообщение',
            'value': '%02d:%02d' % (night.hour, night.minute),
            'hint': '%d %s %s' % (night.day, MONTHS_GEN[night.month - 1], night.year),
        })

    if photos:
        cards.append({'label': 'фото в переписке', 'value': photos})
    if stickers:
        cards.append({'label': 'стикеров', 'value': stickers})
    for k, v in markers.items():
        if v:
            cards.append({'label': 'раз сказано «%s»' % k, 'value': v})

    word_list = [{'w': w, 'n': n} for w, n in words.most_common(8)]
    emoji_list = [{'w': e, 'n': n} for e, n in emojis.most_common(6)]

    stats = {
        'generated': datetime.now().strftime('%Y-%m-%d %H:%M'),
        'sources': [os.path.basename(f) for f in files],
        'total_messages': total,
        'by_author': dict(by_author),
        'top_month': {'ym': ym, 'label': '%s %s' % (MONTHS_NOM[int(mo) - 1], y), 'count': mcount},
        'top_day': {'date': d_iso, 'label': fmt_day(d_iso), 'count': dcount},
        'longest_streak': {
            'minutes': int(round(best['minutes'])),
            'start': best['start'].isoformat() if best['start'] else None,
            'end': best['end'].isoformat() if best['end'] else None,
            'count': best['count'],
        },
        'latest_night': night.isoformat() if night else None,
        'media': {
            'photos': photos,
            'stickers': stickers,
            'voice_messages': voices,
            'round_videos': rounds,
            'voice_plus_round': voices + rounds,
        },
        'markers': markers,
        'words': word_list,
        'emojis': emoji_list,
        'cards': cards,
    }

    with open('stats.json', 'w', encoding='utf-8') as f:
        json.dump(stats, f, ensure_ascii=False, indent=2)

    print('')
    print('Готово: stats.json')
    print('  сообщений всего:      %s' % fmt_num(total))
    print('  по авторам:           %s' % ', '.join('%s — %s' % (k, fmt_num(v)) for k, v in by_author.most_common()))
    print('  активный месяц:       %s (%s)' % (stats['top_month']['label'], fmt_num(mcount)))
    print('  болтливый день:       %s (%s)' % (stats['top_day']['label'], fmt_num(dcount)))
    print('  самая длинная сессия: %s мин, %s сообщений' % (stats['longest_streak']['minutes'], fmt_num(best['count'])))
    print('  фото / стикеры:       %s / %s' % (fmt_num(photos), fmt_num(stickers)))
    print('  голосовые + кружки:   %s + %s = %s' % (voices, rounds, voices + rounds))
    print('  маркеры:              %s' % ', '.join('%s — %s' % (k, fmt_num(v)) for k, v in markers.items() if v))
    print('')
    print('Проверь: если голосовые + кружки дают не 698 — значит один из файлов экспорта не подхватился.')
    print('Число 698 (194 + 344 + 160) в index.html уже вписано жёстко.')


if __name__ == '__main__':
    main()
