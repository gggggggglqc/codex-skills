"""面向财务的汇总、处理清单及逐单证据。所有单号均按文本导出。"""
import csv
import re
import sys
from collections import defaultdict
from pathlib import Path
from datetime import datetime
try:
    import xlsxwriter
except ImportError:
    # 桌面 Codex 自带的纯 Python 包
    runtime=Path.home()/'.cache/codex-runtimes/codex-primary-runtime/dependencies/python/lib'
    for pkg in runtime.glob('python*/site-packages/xlsxwriter'):
        sys.path.append(str(pkg.parent))
    import xlsxwriter
from group_snapshot import NAMES, VERSION

TABS=['01 核对总览','02 差异原因汇总','03 待处理异常','04 跨类型差异','05 跨仓库差异',
      '06 跨期间差异','07 单据差异明细','08 来源审计','09 核对规则']
GROUPS={'普通324':'324 异常出库','普通327':'327 耗材调拨入库单','产销746':'746 工厂生产销售发货拒收退货'}
STOCK={'9':'维修入库','8':'残品入库','10':'归还入库','18':'异常出库','2':'调拨入库'}
ACTIONS={'零数量单边':'确认零数量单是否应生成日志',
         'FMS分组或范围待核':'复核分组白名单及仓库过滤',
         'FMS未匹配，待查同步':'核查同步范围及任务执行记录',
         '状态或到货时间待核':'核查到货状态与未识别退货入账日期',
         '仓库缺失':'补查源单仓库和实际发货情况',
         '归属冲突':'确认普通与产销组织归属',
         '跨期间候选':'确认两侧入账期及截止时间',
         '跨类型候选':'复核单据归类，禁止直接抵销',
         '跨仓库候选':'核实业务仓与库存仓映射'}


def subtype(r):
    msg=r['evidence']
    if '普通105' in msg and r['kind']=='sales_outbound':
        return '105 补邮费/差价'
    if '未识别退货分组' in msg:
        return '未识别退货 '+msg.split('未识别退货分组 ')[1].split('，')[0]
    for k,v in GROUPS.items():
        if k in msg and r['kind'] in ('other_in','other_out'):
            return v
    m=re.search(r'IOM 类型 (\d+) 原因 (\S+?)，',msg)
    if m:
        t,reason=m.groups()
        if t=='1' and reason=='29' and r['kind']=='other_in':
            return '1 / 29 返修入库'
        return t+' '+STOCK.get(t,'其他')+(' · 原因 '+reason if reason not in ('None','空') else '')
    return '—'


def report(out,month,mode,stats,details):
    path=out/f'{month}_集团六类单据_{"逐单" if mode=="full" else "快速"}核对.xlsx'
    temp=path.with_suffix('.part.xlsx')
    wb=xlsxwriter.Workbook(str(temp),{'constant_memory':True,'strings_to_formulas':False,
                                     'strings_to_urls':False,'use_zip64':True})
    def style(**kw):
        return wb.add_format(dict(font_name='Microsoft YaHei',font_size=10,valign='vcenter',
                                  font_color='#153550') | kw)
    title=style(bg_color='#12324B',font_color='#FFFFFF',bold=True,font_size=16,indent=1)
    note=style(bg_color='#E6F4F3',font_color='#165B60',indent=1)
    head=style(bg_color='#136E76',font_color='white',bold=True,align='center')
    text=[style(bg_color=c,indent=1) for c in ('#F1F6FA','#FFFFFF')]
    wrap=[style(bg_color=c,text_wrap=True,indent=1) for c in ('#F1F6FA','#FFFFFF')]
    numeric=[style(bg_color=c,num_format='#,##0.######;[Red]-#,##0.######;0') for c in ('#F1F6FA','#FFFFFF')]
    integer=[style(bg_color=c,num_format='#,##0') for c in ('#F1F6FA','#FFFFFF')]
    warn=style(bg_color='#FFF0DB',font_color='#934D14',bold=True,align='center')
    good=style(bg_color='#D8F2E9',font_color='#10594A',bold=True,align='center')
    total=style(bg_color='#D9E7EF',num_format='#,##0',bold=True)
    sheets=[wb.add_worksheet(t) for t in TABS]
    def table(i,subtitle,headers,widths,n,freeze=1):
        if n>1048573:
            raise ValueError('明细超过单页容量，请查看分类型 CSV')
        ws=sheets[i]
        ws.hide_gridlines(2)
        ws.set_tab_color('#167976' if i<3 else '#497794')
        ws.set_zoom(90)
        ws.set_landscape()
        ws.fit_to_pages(1,0)
        ws.repeat_rows(0,2)
        ws.freeze_panes(3,freeze)
        for col,width in enumerate(widths):
            ws.set_column(col,col,width)
        ws.set_row(0,36)
        ws.merge_range(0,0,0,len(widths)-1,month+'    集团  /  '+TABS[i][3:],title)
        ws.set_row(1,26)
        ws.merge_range(1,0,1,len(widths)-1,subtitle,note)
        ws.set_row(2,27)
        ws.write_row(2,0,headers,head)
        if i and n:
            ws.autofilter(2,0,n+2,len(widths)-1)
        return ws
    def line(ws,j,values,height=23):
        ws.set_row(j,height)
        for col,v in enumerate(values):
            fmt=integer[j%2] if isinstance(v,int) else text[j%2]
            ws.write(j,col,v,fmt)
    scope='全量逐单' if mode=='full' else '快速模式，仅展示汇总异常组合，汇总一致未作逐单结论'
    top=table(0,scope+'    |    数量差 = FMS − IOM    |    每行按单号、商品、仓库、方向核对，来源异常按组列示。详见 03 处理清单和 07 证据。',
        ['业务','核对状态','可比对组合','仓库商品组合','汇总异常','明细异常','汇总未检出','来源异常','重复计一次','涉及单号'],
        [21,21,16,17,14,14,16,14,15,15],6)
    bykind=defaultdict(list)
    groups=defaultdict(list)
    tasks=defaultdict(list)
    for r in details:
        bykind[r['kind']].append(r)
        groups[r['kind'],r['reason']].append(r)
        tasks[r['kind'],r['reason'],r['wh'],subtype(r)].append(r)
    totals=[0]*8
    for j,(k,name) in enumerate(NAMES.items(),3):
        s=stats[k]
        status=('无可比数据' if not s['summary'] else '待核查' if s['detail'] or s['different'] else
                '逐单一致' if mode=='full' else '汇总一致')
        vals=[s['keys'],s['summary'],s['different'],s['detail'],s['offset'] if mode=='full' else None,
              s['conflicts'],s['duplicates'],len({r['code'] for r in bykind[k] if r['code']})]
        line(top,j,[name,status]+vals,30)
        top.write(j,1,status,good if '一致' in status else warn)
        totals=[x+(v or 0) for x,v in zip(totals,vals)]
    top.set_row(9,29)
    top.write(9,0,'六类合计',total)
    top.write(9,1,'按类型加总',total)
    for col,v in enumerate(totals,2):
        c=chr(65+col)
        if col!=6 or mode=='full':
            top.write_formula(9,col,f'=SUM({c}4:{c}9)',total,v)
    top.set_row(10,26)
    top.merge_range(10,0,10,9,'可比对组合为有效 FMS 与 IOM 的单号、商品、方向、仓库并集。FMS 来源异常单列审计，核对结果按行统计。',note)
    top.merge_range(11,0,11,9,'优先核查    /    按异常明细行数排序，同组先核一张样单，再确认影响范围。',head)
    ordered=sorted(tasks.items(),key=lambda x:-len(x[1]))
    for j,((k,why,wh,t),rs) in enumerate(ordered[:5],12):
        top.set_row(j,27)
        top.write(j,0,NAMES[k],text[j%2])
        top.write(j,1,wh or '仓库缺失',text[j%2])
        top.write(j,2,len(rs),integer[j%2])
        top.merge_range(j,3,j,5,t+' · '+why,text[j%2])
        top.merge_range(j,6,j,9,ACTIONS.get(why,'核对原单及日志明细'),text[j%2])
    for j,statement in enumerate([
        '“汇总未检出”是汇总一致但逐单异常的明细行。该列与来源异常均已计入明细异常。涉及单号按类型内去重。',
        '单边记录的缺失侧留空，差额按存在侧带符号列示。来源冲突、关键字段缺失的差额留空。重复计一次为审计项。',
        '补查只用于解释差异。未匹配仍需确认业务是否应同步，不能据此认定漏记。' if all(x['diagnosed'] for x in stats.values()) else '本批存在未执行的联网补查，见 09 核对规则。'],18):
        top.set_row(j,25)
        top.merge_range(j,0,j,9,statement,note)
    ws=table(1,'各组单号和仓库独立去重，同一单号可能涉及多个原因。', ['核对类型','差异分类','明细行','涉及单号','涉及仓库','处理建议'],
             [22,30,14,14,14,49],len(groups))
    for j,((k,why),rs) in enumerate(sorted(groups.items(),key=lambda x:-len(x[1])),3):
        line(ws,j,[NAMES[k],why,len(rs),len({r['code'] for r in rs if r['code']}),
                   len({w for r in rs for w in r['wh'].split(';') if w}),ACTIONS.get(why,'核对原单和日志明细')])
    ws=table(2,'按仓库和业务类型集中处理。样单可复制至 07 筛选，候选差异均保留。',['核对类型','仓库','业务线索','差异分类','明细行','样单号','样例商品','核查动作'],
             [20,17,40,28,12,33,30,44],len(tasks),2)
    for j,((k,why,wh,t),rs) in enumerate(ordered,3):
        line(ws,j,[NAMES[k],wh,t,why,len(rs),rs[0]['code'],rs[0]['sku'],ACTIONS.get(why,'核对原单和日志明细')])
    for i,label in enumerate(('跨类型候选','跨仓库候选','跨期间候选',None),3):
        rs=[r for r in details if r['reason']==label or (label=='跨期间候选' and '；跨期间候选' in r['evidence'])] if label else sorted(details,key=lambda r:(r['scope']!='汇总一致',r['diff'] is not None,r['kind'],r['wh'],r['code']))
        ws=table(i,'数量差 = FMS − IOM。空值表示单边未匹配或待确认。补查结果只作线索。' if rs else
                 '本批未检出符合条件的候选。多对多、跨表缺少关联标识等情况仍需单独复核。',
                 ['核对类型','单号','商品编码','方向','仓库','FMS 数量','IOM 数量','差额','差异分类','汇总状态','业务线索','证据'],
                 [20,32,31,9,16,15,15,15,28,15,37,76],len(rs),2)
        for j,r in enumerate(rs,3):
            line(ws,j,[NAMES[r['kind']],r['code'],r['sku'],'入' if r['direction']=='in' else '出',r['wh']],max(52,18*(1+len(r['evidence'])//39)))
            for col,key in [(5,'fms'),(6,'iom')]:
                if r[key] is not None:
                    ws.write_number(j,col,float(r[key]),(integer if r[key]==int(r[key]) else numeric)[j%2])
            if r['diff'] is not None:
                ws.write_formula(j,7,f'=ROUND(F{j+1}-G{j+1},6)',(integer if r['diff']==int(r['diff']) else numeric)[j%2],float(r['diff']))
            ws.write_row(j,8,[r['reason'],r['scope'],subtype(r)],text[j%2])
            ws.write(j,11,r['evidence'].replace('原因 None','原因空'),wrap[j%2])
    audit=[]
    for k in NAMES:
        with (out/(k+'_detail_source_audit.csv')).open(encoding='utf-8-sig') as f:
            audit.extend(csv.DictReader(f))
    ws=table(7,'两来源同量同分布计一次，冲突不代选。原始记录见各类型 detail_source_audit.csv。' if audit else '该批次来源审计无记录。',
             ['类型','单号','商品编码','判定','保留来源','普通仓库','产销仓库','普通数量','产销数量','说明'],
             [21,32,30,20,16,20,20,16,16,67],len(audit))
    for j,r in enumerate(audit,3):
        line(ws,j,[NAMES[r['reconcile_type']],r['order_code'],r['goods_code'],r['decision'],
             {'common':'普通','factory':'产销'}.get(r['retained_source'],''),r['common_warehouse_codes'],
             r['factory_warehouse_codes'],r['common_num'],r['factory_num']],42)
        ws.write(j,9,r['failure_reason'],wrap[j%2])
    rules=[
        ('版本','V'+VERSION,scope,'沿用 V1.0.6 集团业务范围，排除跨境、仓内调拨等既定例外。'),
        ('账期',month,'集团 · 数量','FMS 按业务日，IOM 按账务、到货或仓库发货时间取当月。各类型独立只读快照。'),
        ('采购入库','billing_time','PRK 取到货','其他取实际，均含残品。采购退货按出库方向。自采工厂业务归其他入库。'),
        ('其他出入库','billing_time','实际正品及残品','出库类型 18 取到货减实际。保留代发仓白名单，仓内及跨境调拨按既定条件剔除。'),
        ('退货应收','arrive_time','40 / 50 / 60 / 70','到货含残品。未识别退货可能满 30 天入账，需复核分组 167、436。'),
        ('无单退货','arrive_time','10 / 20 / 30 / 40','到货含残品。两种退货均不排除代发仓。'),
        ('销售出库','warehouse_delivery_time','完成状态 7','核对实际发货量，按原规则排除符合全部条件的空仓零实发 GBSA。'),
        ('关联检查','类型或仓库错位','严格一对一','同单同商品同方向，一侧只在 FMS，另一侧只在 IOM，差额相反且仅变更一个维度。'),
        ('证据限制','原始日志及主表','范围外只做诊断','跨期为时间候选，业务字段以当次单据为准。不同商品不汇总数量。'),
        ('生成时间',str(datetime.now())[:19],'下列为取数起止时间','每个类型的原始数据校验值见 snapshots 下对应 done.json。')]
    rules.extend((NAMES[k],s['started'][:19],s['ended'][:19],'差异补查已执行或无需补查' if s['diagnosed'] else '离线运行，未补查') for k,s in stats.items())
    ws=table(8,'执行依据与覆盖范围    /    以同目录 CSV 和批次记录为准。',['项目','字段或开始时间','条件或结束时间','口径说明'],[23,32,34,80],len(rules))
    for j,row in enumerate(rules,3):
        line(ws,j,row[:3],39)
        ws.write(j,3,row[3],wrap[j%2])
    wb.close()
    temp.replace(path)
    return path
