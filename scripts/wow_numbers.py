#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""wow_numbers.py — 把 wow-forever 数据基底里的「稿子会引用的数」现算成一份素材文本。

为什么要这么薄薄一层（2026-10-19，计划 §八 阻塞项 5 / 交接档 §3.3 决定 B）：
`src/draft_audit.py` 的「数字出处」项拿素材反查正文数字，素材只有 video2text 自己那份库，
教程线引用的 38 / 6,626 / 20,528 这些全在隔壁仓库的 json 里，机检一律判「查无出处」。
号主当天拍板加这条数据源。加的方式**不是**把整个 wow 数据目录塞进反查池——
14MB 的 json 里 2 到 4 位的数几乎无所不有，任何编出来的数都能"对上"，那道门就白装了。
这里只现算**页面自己会显示、或者由页面口径直接推出来**的那批聚合数，
每个数带一行算法说明，写稿的人对着它抄，体检的人对着它查。

用法：
  python3 scripts/wow_numbers.py                 # 打到标准输出
  python3 scripts/wow_numbers.py -o /tmp/wow.txt # 存成文件
  python3 scripts/audit_draft.py <稿.md> --sources /tmp/wow.txt   # 接进数字出处核对

数据源目录可用 --wow 覆盖，默认 ~/Documents/project/wow-forever/wow-forever-web/src/data。
"""
import argparse
import json
import os
import re
import sys

SUM_KEYS = ['力量', '敏捷', '耐力', '智力', '精神', '护甲']
# 纸娃娃上的中文部位名 → bis.json 里 alts 用的英文部位键（照 app/src/pages/BisPage.vue 的口径）
SLOT_KEY = {'头部': 'head', '项链': 'neck', '肩部': 'shoulder', '背部': 'back',
            '胸部': 'chest', '手腕': 'wrist', '手': 'hands', '腰部': 'waist',
            '腿部': 'legs', '脚': 'feet', '主手': 'mainhand', '副手': 'offhand',
            '远程': 'ranged', '手指': 'finger', '饰品': 'trinket', '圣物': 'relic'}
DEFAULT_WOW = os.path.expanduser(
    '~/Documents/project/wow-forever/wow-forever-web/src/data')


def _load(path):
    with open(path, encoding='utf-8') as fh:
        return json.load(fh)


def _stat_sum(doll_items, det):
    """逐字照 app/src/pages/BisPage.vue 的 sum computed 再写一遍：
    只认「+N 力量/敏捷/耐力/智力/精神」和「N 点护甲 / 护甲值 N」两类行。"""
    out = {}
    for iid in doll_items:
        lines = ((det.get(str(iid)) or {}).get('st')) or []
        for raw in lines:
            s = str(raw).strip()
            m = re.match(r'^\+\s*(\d+)\s*(力量|敏捷|耐力|智力|精神)$', s)
            if m:
                out[m.group(2)] = out.get(m.group(2), 0) + int(m.group(1))
                continue
            m = re.match(r'^(\d+)\s*点护甲$', s) or re.match(r'^护甲值\s*(\d+)$', s)
            if m:
                out['护甲'] = out.get('护甲', 0) + int(m.group(1))
    return out


def _counts_line(name, counts):
    parts = ['%s=%s' % (k, counts[k]) for k in sorted(counts)]
    return '%s meta.counts: %s' % (name, ' '.join(parts))


def build(wow_dir, demo_set='hunter', demo_fac='alliance'):
    out = []
    out.append('# 由 scripts/wow_numbers.py 现算，数据目录 %s' % wow_dir)
    out.append('# 这一份是 draft_audit「数字出处」的素材池：稿子里的数能在下面找到，')
    out.append('# 找不到就当作"查无出处"处理。聚合口径全部写在每一行前面。')

    bis = _load(os.path.join(wow_dir, 'bis.json'))
    sets = bis['sets']
    out.append('')
    out.append(_counts_line('bis.json', bis['meta']['counts']))
    out.append('bis.json 现算：sets=%d（数出来的，和 meta.counts 对拍）' % len(sets))

    cells = 0
    per_class = {}
    for s in sets:
        cells += len(s['doll']['alliance']) + len(s['doll']['horde'])
        per_class[s['clsCn']] = per_class.get(s['clsCn'], 0) + 1
    out.append('纸娃娃格数现算：38 套 × 联盟/部落两份逐格相加 dollCells=%d' % cells)
    out.append('职业条现算（名字后面的套数）：' +
               ' '.join('%s %d' % (k, v) for k, v in per_class.items()))
    out.append('每套的阵营名单份数：alliance 与 horde 各一份；套数=%d，等级档=%s'
               % (len(sets), bis['meta'].get('level')))

    det = _load(os.path.join(wow_dir, 'items-detail.json'))
    out.append('')
    out.append(_counts_line('items-detail.json', det['meta']['counts']))

    items = _load(os.path.join(wow_dir, 'items.json'))
    out.append(_counts_line('items.json', items['meta'].get('counts') or {}))
    by_id = {}
    for x in items['items']:
        by_id[str(x['id'])] = x

    world = _load(os.path.join(wow_dir, 'world.json'))
    rares = world.get('rares') or []
    zones = set()
    marked = 0
    for r in rares:
        zones.add(r.get('zone'))
        if r.get('mark'):
            marked += 1
    out.append('world.json 现算：rares=%d（其中带标点 %d），zone 去重=%d'
               % (len(rares), marked, len([z for z in zones if z])))

    # 演示那一套：把页面上会显示的数逐个摊开，供教程稿逐格引用
    s = next((x for x in sets if x['id'] == demo_set), None)
    if s:
        doll = s['doll'][demo_fac]
        refs = (s.get('refs') or {}).get(demo_fac) or {}
        out.append('')
        out.append('# 演示套：%s（%s · %s · %s 级），下面每个数都是页面同一屏会显示的值'
                   % (s['clsCn'], s['clsCn'], s['mode'], s['level']))
        out.append('部位数=%d' % len(doll))
        rows = []
        for c in doll:
            it = by_id.get(str(c['item'])) or {}
            alt = (s['alts'][demo_fac]).get(SLOT_KEY.get(c['slot'], ''), [])
            r = refs.get(str(c['item'])) or {}
            sk = r.get('skill')
            rows.append('%s %s 装等%s 需要%s 可换%d %s' % (
                c['slot'], it.get('name'), it.get('ilvl'), it.get('rlvl'),
                len(alt) if alt else 0, ('技能点' + str(sk)) if sk is not None else ''))
        out.append('\n'.join(rows))
        out.append('演示套物品编号：%s' % ' '.join(str(c['item']) for c in doll))
        # 同部位备选：教程稿会逐件引用"换一件要什么"，这些件的装等/需要等级/技能点同样要有出处
        alts = (s.get('alts') or {}).get(demo_fac) or {}
        for slot, key in [(c['slot'], SLOT_KEY.get(c['slot'])) for c in doll]:
            for iid in (alts.get(key) or []):
                it = by_id.get(str(iid)) or {}
                r = refs.get(str(iid)) or {}
                sk = r.get('skill')
                out.append('备选 %s %s 编号%s 装等%s 需要%s %s' % (
                    slot, it.get('name'), iid, it.get('ilvl'), it.get('rlvl'),
                    ('技能点' + str(sk)) if sk is not None else ''))
        for k, v in sorted(_stat_sum([c['item'] for c in doll], det['items']).items()):
            out.append('属性合计 %s=%s' % (k, v))
        ench = (s.get('enchants') or {}).get(demo_fac) or []
        cons = (s.get('consumables') or {}).get(demo_fac) or []
        out.append('附魔条数=%d 技能点=%s' % (len(ench),
                   ' '.join(str(e.get('skill')) for e in ench if e.get('skill') is not None)))
        out.append('消耗品件数=%d 物品编号=%s' % (len(cons), ' '.join(str(x) for x in cons)))
    return '\n'.join(out) + '\n'


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--wow', default=DEFAULT_WOW)
    ap.add_argument('--set', dest='demo_set', default='hunter')
    ap.add_argument('--fac', dest='demo_fac', default='alliance')
    ap.add_argument('-o', '--output')
    args = ap.parse_args()
    if not os.path.isdir(args.wow):
        sys.exit('找不到 wow 数据目录：%s' % args.wow)
    text = build(args.wow, args.demo_set, args.demo_fac)
    if args.output:
        with open(args.output, 'w', encoding='utf-8') as fh:
            fh.write(text)
        print('写出 %s（%d 字）' % (args.output, len(text)))
    else:
        sys.stdout.write(text)
    return 0


if __name__ == '__main__':
    sys.exit(main())
