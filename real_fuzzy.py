"""Преобразование выбранных товаров в входы нечёткой модели."""
import json, math
from pathlib import Path
from fuzzy_engine import infer
from engine import TRUE, FALSE
from checker import evaluate
from domain import load_catalog, PARTS
from prices import quote, load_json, CACHE
ROOT=Path(__file__).resolve().parent

def calculate(selection,budget,scenario='Игры Full HD',historical=False):
    if not math.isfinite(budget) or budget<=0:raise ValueError('Укажите положительный бюджет в рублях.')
    cfg=json.loads((ROOT/'data/fuzzy_inputs.json').read_text(encoding='utf-8'))
    task=cfg['scenarios'][scenario];catalog=load_catalog()
    if any(k not in selection for k in PARTS):raise ValueError('Сначала выберите все восемь комплектующих.')
    chosen={k:next((v for v in catalog[k] if v['model']==selection[k]),None) for k in PARTS}
    if any(v is None for v in chosen.values()):raise ValueError('Одна из моделей отсутствует в каталоге.')
    checked=evaluate(selection,None)
    # Fuzzy quality never overrides a known compatibility failure.
    if any(c['status']==FALSE for c in checked['checks']):
        raise ValueError('В сборке есть несовместимые детали. Исправьте красные проверки на вкладке «Сборка и результат».')
    cpu,gpu,ram,psu=[chosen[k] for k in ['процессор','видеокарта','озу','БП']]
    cpu_score=task['cpu'][cpu['класс']]
    if gpu['класс']=='нет':
        if cpu.get('графика')!='да':raise ValueError('Нет дискретной видеокарты и встроенной графики.')
        gpu_score=task['integrated']
    else:gpu_score=task['gpu'][gpu['класс']]
    ram_score=min(100,100*float(ram['объём'])/task['ram_gb'])
    performance=min(cpu_score,gpu_score,ram_score)
    required=math.ceil((float(cpu['оценка_Вт'])+float(gpu['оценка_Вт'])+100)*1.25)
    power=float(psu['мощность'])
    reserve=max(0,min(100,100*(power-required)/required))
    pricing=quote(selection);rows=[]
    if not historical:
        total=pricing['total_kopecks']
        if total is None:raise ValueError('Нет полного набора актуальных цен. Обновите цены на первой вкладке либо явно включите учебный расчёт по сохранённым ценам.')
        total/=100
        rows=pricing['rows']
    else:
        offers=load_json(CACHE,{'offers':{}})['offers'];total=0
        for k,v in chosen.items():
            if k=='видеокарта' and v['класс']=='нет':continue
            offer=offers.get(v.get('shop_id'))
            if not offer or offer.get('currency')!='RUB' or offer.get('hidden') or offer.get('preorder') or not offer.get('price_kopecks'):
                raise ValueError('Нет пригодной сохранённой цены: '+v['model'])
            total+=offer['price_kopecks']/100
            rows.append({'model':v['model'],'price_rub':offer['price_kopecks']/100,'fetched_at':offer.get('fetched_at')})
    # 100 at <=80% of budget, 50 exactly on budget, 0 at >=120%.
    affordability=max(0,min(100,250*(1.2-total/budget)))
    inputs={'performance':performance,'budget':affordability,'upgrade':reserve}
    kb=json.loads((ROOT/'data/fuzzy_knowledge.json').read_text(encoding='utf-8'))
    outputs=[]
    for model in ['single','multi']:
        for impl in ['mamdani','larsen','kleene','lukasiewicz']:
            for mechanism in (['relation_first','rule_first','truth'] if model=='single' else ['truth']):
                outputs.append(infer(kb,model,inputs,mechanism,impl,'max'))
    warnings=[c['label'] for c in checked['checks'] if c['status']!=TRUE]
    return {'selection':selection,'scenario':scenario,'budget_rub':budget,'total_rub':total,'historical_prices':historical,'prices':rows,'inputs':inputs,'source_values':{'cpu_class':cpu['класс'],'cpu_score':cpu_score,'gpu_class':gpu['класс'],'gpu_score':gpu_score,'ram_gb':ram['объём'],'ram_required_gb':task['ram_gb'],'ram_score':ram_score,'required_power_w':required,'psu_w':power},'unknown_checks':warnings,'results':outputs}
