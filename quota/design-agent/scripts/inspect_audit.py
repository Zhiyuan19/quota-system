# -*- coding: utf-8 -*-
import json, sys, io
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

book = json.load(open(r'//wsl.localhost/Ubuntu-22.04/home/clawhelper/telechat-latest/quota/design-agent/reports/audit_20261202.json', encoding='utf-8'))

def show(name, rows=None, maxlen=160):
    s = book['sheets'][name]
    print(f"\n##### {name} | {s['state']} | {s['dimension']} | freeze={s['freeze_panes']} | merged={s['merged'][:12]}")
    print("  col_widths:", {k: v for k, v in list(s['col_widths'].items())[:30]})
    print("  row_heights(non-default):", {k: v for k, v in list(s['row_heights'].items())[:20]})
    rset = set(rows) if rows else None
    for r in s['rows']:
        if rset is not None and r['r'] not in rset:
            continue
        parts = []
        for coord, info in r['cells'].items():
            v = str(info['v']).replace('\n', '\\n')
            if len(v) > maxlen:
                v = v[:maxlen] + '…'
            extra = ''
            if 'cached' in info:
                extra = f" [→{str(info['cached'])[:30]}]"
            parts.append(f"{coord}={v}{extra}")
        print(f" r{r['r']}: " + ' | '.join(parts))

show('修改情况')
show('设备规格')
show('设备清单', maxlen=60)
show('功耗表', maxlen=60)
show('引用表', maxlen=80)
show('机柜正视图', maxlen=50)
show('带内管理端口表', rows=list(range(1, 12)) + [30, 60, 75, 76], maxlen=70)
show('布线表', rows=[1,2,3,4,5,6,28,29], maxlen=90)
show('耗材表', rows=list(range(1, 14)) + [60, 100, 146, 147, 148], maxlen=110)
show('面板、端口、规格')
show('风冷舱功耗表', rows=list(range(1, 16)) + [60, 100, 130, 131, 132], maxlen=60)
show('IPS', rows=[1,2,3,4,5,26,27,28], maxlen=70)
show('EU', rows=[1,2,3,4,5,80,82,84], maxlen=70)
show('抗D', rows=[1,2,3,4,5,60,62], maxlen=70)

# find #REF in defined names
print("\n##### defined names with #REF!")
for k, v in book['defined_names']['names'].items():
    if v and '#REF' in str(v):
        print(" ", k, '=>', v)
print("defined names sample:")
for k in list(book['defined_names']['names'])[:80]:
    print("  ", k, '=>', book['defined_names']['names'][k])
