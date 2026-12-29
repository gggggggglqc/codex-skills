"""Render a product state diagram from local JSON. Python 3.9+, no network or packages."""
import argparse
import json
import math
import unicodedata
from html import escape
from pathlib import Path

COLORS = {'main':'#009beb', 'back':'#f1af00', 'stop':'#e7473d'}
DX, DY = 260, 176
W, H = 116, 60


def require(ok, why):
    if not ok:
        raise ValueError(why)


def width(s):
    return sum(15 if unicodedata.east_asian_width(c) in 'WFA' else 8 for c in s)


def point(pair):
    x,y = pair
    require(all(type(n) in (int,float) and math.isfinite(n) for n in (x,y)), '坐标必须为数值')
    return (round(x*DX),round(y*DY))


def text(x,y,lines,color='#142739',mask=False):
    parts=[]
    if mask:
        w=max(map(width,lines))+14
        h=len(lines)*18+5
        parts.append(f'<rect x="{x-w/2}" y="{y-h/2}" width="{w}" height="{h}" fill="white"/>')
    for i,s in enumerate(lines):
        baseline=y+(i-(len(lines)-1)/2)*18+5
        parts.append(f'<text x="{x}" y="{baseline}" fill="{color}">{escape(s)}</text>')
    return ''.join(parts)


def tip(a,b,shape):
    x,y=a
    dx,dy=b[0]-x,b[1]-y
    require((dx==0) != (dy==0), '连线需水平或垂直，请检查折点')
    if dx:
        return (x+int(math.copysign(W//2-(9 if shape=='slant' else 0),dx)),y)
    return (x,y+int(math.copysign(H//2,dy)))


def render(spec):
    nodes=spec['nodes']
    require(nodes and spec['edges'], '缺少状态或流转')
    locations={}
    shapes={}
    boxes=[]
    paths=[]
    labels=[]
    bounds=[]
    seen=set()
    for key,row in nodes.items():
        label,col,level,*args=row
        shape=args[0] if args else 'state'
        require(shape in ('start','state','final','slant'), '节点形状无效')
        require(label.strip() and len(label.splitlines())<=2 and max(map(width,label.splitlines()))<=W-6, '节点名称请分成不超过两行的短语 '+label)
        x,y=point((col,level))
        require(all(abs(x-a)>=W or abs(y-b)>=H for a,b in locations.values()), '节点重叠 '+label)
        locations[key]=(x,y)
        shapes[key]=shape
        bounds.extend([(x-W//2,y-H//2),(x+W//2,y+H//2)])
        if shape=='slant':
            box=f'<path d="M{x-40} {y-30}h98l-18 60h-98Z"/>'
        else:
            r=10 if shape in ('start','final') else 0
            box=f'<rect x="{x-W//2}" y="{y-H//2}" width="{W}" height="{H}" rx="{r}"/>'
        boxes.append('<g fill="url(#shade)" stroke="#80868b">'+box+'</g>'+text(x,y,label.splitlines()))
    for edge in spec['edges']:
        src,dst,role,action,*extra=edge
        opts=extra[0] if extra else {}
        require(src in nodes and dst in nodes, f'节点不存在 {src} → {dst}')
        require(shapes[src] not in ('final','slant') and shapes[dst]!='start', '终态有出线或起点有入线')
        require(role.strip() and action.strip(), '请明确角色和动作，缺失时注明待确认')
        key=(src,dst,role,action)
        require(key not in seen, '重复流转 '+str(key))
        seen.add(key)
        kind=opts.get('kind','main')
        require(kind in COLORS,'线型无效')
        color=COLORS[kind]
        pts=[locations[src]]+[point(p) for p in opts.get('via',[])]+[locations[dst]]
        pts[0]=tip(pts[0],pts[1],shapes[src])
        pts[-1]=tip(pts[-1],pts[-2],shapes[dst])
        segments=list(zip(pts,pts[1:]))
        for (x,y),(u,v) in segments:
            require((x==u)!=(y==v), '请检查折点 '+str(key))
            for other,(a,b) in locations.items():
                if other in (src,dst):
                    continue
                require(max(x,u)<=a-W/2 or min(x,u)>=a+W/2 or max(y,v)<=b-H/2 or min(y,v)>=b+H/2, '线穿过节点 '+other+'，请加折点')
        bounds.extend(pts)
        route=' '.join(f'{x},{y}' for x,y in pts)
        title=' → '.join([nodes[src][0],role+' '+action,nodes[dst][0]])
        paths.append(f'<polyline fill="none" points="{route}" stroke="{color}" stroke-width="1.6" stroke-linejoin="round" marker-end="url(#{kind})"><title>{escape(title)}</title></polyline>')
        def length(seg):
            (x,y),(u,v)=seg
            return abs(x-u)+abs(y-v)
        a,b=segments[opts['segment']] if 'segment' in opts else max(segments,key=length)
        ratio=opts.get('at',.5)
        require(.05<=ratio<=.95,'标签位置超出连线')
        x=round(a[0]+(b[0]-a[0])*ratio)
        y=round(a[1]+(b[1]-a[1])*ratio)
        lines=[role,action]
        label_w=max(map(width,lines))+14
        room=min(ratio,1-ratio)*length((a,b))*2
        require(room >= (label_w+18 if a[1]==b[1] else 59),'请拉开节点或移动标签 '+str(key))
        labels.append(text(x,y,lines,mask=True))
        bounds.extend([(x-label_w/2,y-22),(x+label_w/2,y+22)])
        if opts.get('note'):
            require(a[1]==b[1], '附注应放在水平线段下方')
            note=opts['note']
            labels.append(text(x,y+36,[note],'#d62828',True))
            bounds.extend([(x-width(note)/2-8,y+23),(x+width(note)/2+8,y+50)])
    require(set(nodes)=={s for e in seen for s in e[:2]},'存在未连接的状态')
    xs,ys=zip(*bounds)
    left,top=math.floor(min(xs))-24,math.floor(min(ys))-24
    w,h=math.ceil(max(xs))-left+24,math.ceil(max(ys))-top+24
    markers=''.join(f'<marker id="{k}" viewBox="0 0 10 10" refX="10" refY="5" markerUnits="userSpaceOnUse" markerWidth="10" markerHeight="10" orient="auto"><path d="M0 0L10 5L0 10L3 5Z" fill="{color}"/></marker>' for k,color in COLORS.items())
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="{left} {top} {w} {h}" role="img">'
            f'<title>{escape(spec["title"])}</title><defs><linearGradient id="shade" x2="0" y2="1"><stop stop-color="#f6f6f6"/><stop offset="1" stop-color="#e6e6e6"/></linearGradient>{markers}</defs>'
            f'<rect x="{left}" y="{top}" width="{w}" height="{h}" fill="white"/>'
            '<g font-family="Microsoft YaHei, PingFang SC, Noto Sans CJK SC, sans-serif" font-size="14" text-anchor="middle">'
            +'\n'.join(paths+boxes+labels)+'</g></svg>\n')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source',type=Path)
    parser.add_argument('target',type=Path)
    args=parser.parse_args()
    require(args.target.suffix.lower()=='.svg' and args.target.resolve()!=args.source.resolve(),'请指定独立的 .svg 输出路径')
    svg=render(json.loads(args.source.read_text(encoding='utf-8-sig')))
    args.target.write_text(svg,encoding='utf8')
